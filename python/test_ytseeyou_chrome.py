"""Tests for ytseeyou_chrome. Chrome itself is never started."""
import unittest
import urllib.error
import urllib.request
from unittest import mock

import ytseeyou_chrome as chrome
from ytseeyou_core import UserError

URLS = ["https://youtu.be/aqz-KE-bpKQ?t=90", "https://youtu.be/eRsGyueVLvQ"]


class ChromePlayerTests(unittest.TestCase):
    def open(self, urls, separate_windows):
        player = chrome.ChromePlayer()
        with (mock.patch.object(chrome, "find_chrome", return_value="chrome.exe"),
              mock.patch.object(chrome.subprocess, "Popen") as popen):
            player.open_muted(urls, separate_windows)
        self.addCleanup(player._server.server_close)
        self.addCleanup(player._server.shutdown)
        return [call.args[0] for call in popen.call_args_list]

    def test_windows_and_tabs(self):
        windows = self.open(URLS, True)
        self.assertEqual([len(c) for c in windows], [2, 2])
        self.assertTrue(all(c[1].startswith("--app=http://127.0.0.1:") for c in windows))
        (tabs,) = self.open(URLS, False)
        self.assertEqual((tabs[1], len(tabs)), ("--new-window", 4))

    def test_served_page_plays_muted(self):
        url = self.open(URLS, True)[0][1].removeprefix("--app=")
        with urllib.request.urlopen(url, timeout=5) as reply:
            page = reply.read().decode()
        self.assertIn("https://www.youtube.com/embed/aqz-KE-bpKQ?autoplay=1&amp;mute=1&amp;start=90", page)
        with self.assertRaises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(url.partition("?")[0], timeout=5)
        refused.exception.close()

    def test_autoplay_can_be_turned_off(self):
        self.assertIn("?autoplay=0&amp;mute=1", chrome.render_page(chrome.page_query(URLS, 0, autoplay=False)))

    def test_bad_queries_are_refused(self):
        good = chrome.page_query(URLS, 0, chrome.REPEAT)
        self.assertIsNotNone(chrome.render_page(good))
        for bad in ("", good.replace("aqz-KE-bpKQ", "%22%3E%3Cscript"), good.replace("start=90", "start=x"),
                    good.replace("number=1", "number=3"), good.replace("count=2", "count=0"),
                    good.replace("loop=", "loop=%22,"), good.partition("loop=")[0] + "loop=,"):
            with self.subTest(bad):
                self.assertIsNone(chrome.render_page(bad))

    def test_what_happens_when_a_video_ends(self):
        urls = [*URLS, "https://youtu.be/jNQXAC9IVRw"]
        for at_end, index, expected in (
            (chrome.REPEAT, 1, "&amp;loop=1&amp;playlist=eRsGyueVLvQ\""),
            (chrome.NEXT, 1, "&amp;loop=1&amp;playlist=eRsGyueVLvQ,jNQXAC9IVRw,aqz-KE-bpKQ\""),
        ):
            with self.subTest(at_end):
                self.assertIn(expected, chrome.render_page(chrome.page_query(urls, index, at_end)))
        self.assertNotIn("loop=1", chrome.render_page(chrome.page_query(urls, 1)))
        alone = chrome.render_page(chrome.page_query(URLS[:1], 0, chrome.NEXT))
        self.assertIn("playlist=aqz-KE-bpKQ\"", alone)

    def test_user_errors(self):
        with self.assertRaises(UserError):
            chrome.ChromePlayer().open_muted(["https://www.youtube.com/@channel"], True)
        with mock.patch.object(chrome, "find_chrome", return_value=""), self.assertRaises(UserError):
            chrome.ChromePlayer().open_muted(URLS, True)
        with (mock.patch.object(chrome, "find_chrome", return_value="chrome.exe"),
              mock.patch.object(chrome.subprocess, "Popen", side_effect=PermissionError),
              self.assertRaises(UserError)):
            chrome.ChromePlayer().open_muted(URLS, True)


if __name__ == "__main__":
    unittest.main()
