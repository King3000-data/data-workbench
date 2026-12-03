"""The engine stops only when its window is closed: never because of sleep, a hidden window or hours idle."""
import threading
import time
import unittest

from workbench.studio import server


class FakeWindow:
    def __init__(self):
        self.closed = threading.Event()

    def wait(self):
        self.closed.wait()


class FakeServer:
    def __init__(self):
        self.stopped = threading.Event()

    def shutdown(self):
        self.stopped.set()


class Studio:
    def __init__(self):
        self.last_ping, self.last_bye = time.time(), 0.0


class WindowLifeTests(unittest.TestCase):
    def test_runs_while_window_is_open_even_with_no_pings(self):
        studio, httpd, win = Studio(), FakeServer(), FakeWindow()
        studio.last_ping = time.time() - 10 * 3600  # asleep overnight: no pings for ten hours
        server.watch_windows(studio, httpd, win, handoff=0.05, settle=0.05, tick=0.05)
        time.sleep(0.4)
        self.assertFalse(httpd.stopped.is_set())
        win.closed.set()  # now the window is closed
        self.assertTrue(httpd.stopped.wait(2))

    def test_a_goodbye_while_the_window_is_open_is_ignored(self):
        studio, httpd, win = Studio(), FakeServer(), FakeWindow()
        server.watch_windows(studio, httpd, win, grace=0.05, handoff=0.05, settle=0.05, tick=0.05)
        studio.last_bye = time.time() + 1  # e.g. a reload, or Edge parking the page
        time.sleep(0.4)
        self.assertFalse(httpd.stopped.is_set())
        win.closed.set()

    def test_plain_browser_tab_stops_after_an_unanswered_goodbye(self):
        studio, httpd = Studio(), FakeServer()
        server.watch_windows(studio, httpd, None, grace=0.1, tick=0.05)
        time.sleep(0.3)
        self.assertFalse(httpd.stopped.is_set())  # no goodbye: keeps running however long
        studio.last_bye = time.time() + 0.01
        self.assertTrue(httpd.stopped.wait(2))


if __name__ == '__main__':
    unittest.main()
