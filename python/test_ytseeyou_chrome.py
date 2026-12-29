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

    def test_served_page_is_muted_and_does_not_autoplay(self):
        url = self.open(URLS, True)[0][1].removeprefix("--app=")
        with urllib.request.urlopen(url, timeout=5) as reply:
            page = reply.read().decode()
        self.assertIn("https://www.youtube.com/embed/aqz-KE-bpKQ?mute=1&amp;start=90", page)
        self.assertNotIn("autoplay=1", page)
        with self.assertRaises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(url.partition("?")[0], timeout=5)
        refused.exception.close()

    def test_bad_queries_are_refused(self):
        good = chrome.page_query(URLS[0], 1, 2)
        self.assertIsNotNone(chrome.render_page(good))
        for bad in ("", good.replace("aqz-KE-bpKQ", "%22%3E%3Cscript"), good.replace("start=90", "start=x"),
                    good.replace("number=1", "number=3"), good.replace("count=2", "count=0")):
            with self.subTest(bad):
                self.assertIsNone(chrome.render_page(bad))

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
