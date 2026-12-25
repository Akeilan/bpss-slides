"""A stand-in org.freedesktop.ScreenSaver for the tests (SR-71): run only on a private session
bus (dbus-run-session). fake_screensaver.py LOG [short] [slow]

Logs each call to LOG as one line: "Inhibit COOKIE APP|REASON" or "UnInhibit COOKIE". With
"short" it answers on /ScreenSaver only; with "slow" it answers Inhibit after a second."""
import sys

from gi.repository import Gio, GLib

XML = """<node><interface name="org.freedesktop.ScreenSaver">
<method name="Inhibit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="u" direction="out"/></method>
<method name="UnInhibit"><arg type="u" direction="in"/></method>
</interface></node>"""
log, opts = sys.argv[1], set(sys.argv[2:])
state = {"next": 41}


def note(line):
    with open(log, "a") as f:
        f.write(line + "\n")


def call(conn, sender, path, iface, method, params, inv):
    if method == "Inhibit":
        app, reason = params.unpack()
        state["next"] += 1
        cookie = state["next"]
        note("Inhibit %d %s|%s" % (cookie, app, reason))
        reply = lambda: (inv.return_value(GLib.Variant("(u)", (cookie,))), False)[1]
        if "slow" in opts:
            GLib.timeout_add(1000, reply)
        else:
            reply()
    elif method == "UnInhibit":
        note("UnInhibit %d" % params.unpack()[0])
        inv.return_value(None)


def acquired(conn, name):
    note("ready")


def bus_up(conn, name):
    info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
    conn.register_object("/ScreenSaver" if "short" in opts else "/org/freedesktop/ScreenSaver", info, call, None, None)


Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.ScreenSaver", Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
                 bus_up, acquired, lambda *_: (note("lost"), loop.quit()))
loop = GLib.MainLoop()
loop.run()
