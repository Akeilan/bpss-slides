"""Keeping the screen awake while a slide show runs (SR-71).

The show asks the desktop's screen saver not to blank or lock through the freedesktop
org.freedesktop.ScreenSaver interface on the session bus (Inhibit / UnInhibit), and lets go when
the show ends, its window closes, starting it fails or the app quits. The screen saver also drops
a request when the connection that made it goes away, so a crash cannot leave the screen awake.

Gtk.Application.inhibit is not used: GTK 3 sends it to the GNOME session manager (or the
portal), not to org.freedesktop.ScreenSaver, which is what this desktop's lock listens to.
Nothing here depends on media playing.
"""
import atexit

from gi.repository import Gio, GLib

APP = "bpss-slides"
REASON = "Slideshow running"
NAME = "org.freedesktop.ScreenSaver"
IFACE = "org.freedesktop.ScreenSaver"
# the specification's path first; some screen savers only answer on the short one
PATHS = ("/org/freedesktop/ScreenSaver", "/ScreenSaver")
TIMEOUT_MS = 3000

_held = set()


class Awake:
    """One request to keep the screen awake. hold() and release() may be called any number of
    times and in any order; the request is made at most once and always undone."""

    def __init__(self, reason=REASON):
        self.reason = reason
        self.cookie = None
        self.path = None
        self.wanted = False
        self.pending = False
        self.bus = None

    def hold(self):
        if self.wanted:
            return
        self.wanted = True
        _held.add(self)
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            self.bus = None
            return
        self._ask(0)

    def _ask(self, k):
        if k >= len(PATHS) or self.bus is None:
            self.pending = False
            return
        self.pending = True
        # asynchronous, so a slow or missing screen saver never holds up the show
        self.bus.call(NAME, PATHS[k], IFACE, "Inhibit", GLib.Variant("(ss)", (APP, self.reason)),
                      GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, TIMEOUT_MS, None,
                      self._answered, k)

    def _answered(self, bus, res, k):
        try:
            cookie = bus.call_finish(res).unpack()[0]
        except GLib.Error as e:
            if "UnknownObject" in str(e) or "UnknownMethod" in str(e):
                self._ask(k + 1)
            else:
                self.pending = False
            return
        self.pending = False
        self.cookie, self.path = cookie, PATHS[k]
        if not self.wanted:
            # the show ended before the screen saver answered
            self._uninhibit()

    def release(self):
        self.wanted = False
        _held.discard(self)
        if self.cookie is not None:
            self._uninhibit()

    def _uninhibit(self, sync=False):
        cookie, path, self.cookie = self.cookie, self.path, None
        if cookie is None or self.bus is None:
            return
        args = GLib.Variant("(u)", (cookie,))
        try:
            if sync:
                self.bus.call_sync(NAME, path, IFACE, "UnInhibit", args, None, Gio.DBusCallFlags.NONE,
                                   TIMEOUT_MS, None)
            else:
                self.bus.call(NAME, path, IFACE, "UnInhibit", args, None, Gio.DBusCallFlags.NONE,
                              TIMEOUT_MS, None, None, None)
        except GLib.Error:
            pass


@atexit.register
def _release_all():
    # the app quitting: let go before the connection closes (which would drop it anyway)
    for a in list(_held):
        a.wanted = False
        a._uninhibit(sync=True)
    _held.clear()
