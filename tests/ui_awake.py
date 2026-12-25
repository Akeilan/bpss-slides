# Run inside Presentations (BPSS_TEST_SCRIPT) on an Xvfb display under dbus-run-session.
# SR-71: a running slide show keeps the screen awake: org.freedesktop.ScreenSaver.Inhibit while it
# runs, UnInhibit when it ends, its windows close, starting it fails or the app quits. The screen
# saver here is tests/fake_screensaver.py on the test's private bus; the test stops at once if
# anything else already answers on that name (the desktop's own bus).
import os
import subprocess
import sys
import tempfile
import time
import traceback

from gi.repository import Gio, GLib, Gtk

FAILS = []
HERE = os.path.dirname(os.path.abspath(os.environ["BPSS_TEST_SCRIPT"]))


def pump(t=0.15):
    end = time.time() + t
    while time.time() < end:
        while Gtk.events_pending() and time.time() < end + 1.0:
            Gtk.main_iteration_do(False)
        time.sleep(0.003)


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    sys.stdout.flush()
    if not cond:
        FAILS.append(what)


def owner():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                      GLib.Variant("(s)", ("org.freedesktop.ScreenSaver",)), None, 0, 2000, None)
    return r.unpack()[0]


def finish():
    print("UI FAILED: %d" % len(FAILS) if FAILS else "UI all passed")
    sys.stdout.flush()
    win.deck.modified = False
    os._exit(1 if FAILS else 0)


procs = []


def fake(*opts):
    """Start the stand-in screen saver; returns a function giving its log lines."""
    for p in procs:
        p.terminate()
        p.wait()
    procs.clear()
    for _ in range(100):
        if not owner():
            break
        pump(0.05)
    log = tempfile.mktemp(suffix=".log")
    procs.append(subprocess.Popen([sys.executable, os.path.join(HERE, "fake_screensaver.py"), log] + list(opts)))
    lines = lambda: open(log).read().split("\n")[:-1] if os.path.exists(log) else []
    for _ in range(200):
        if "ready" in lines():
            break
        pump(0.05)
    return lambda: [l for l in lines() if l != "ready"]


def start_show():
    win.show_state = None
    win.run("show-start")
    return win.show_state


def wait_for(get, n, t=4.0):
    end = time.time() + t
    while time.time() < end and len(get()) < n:
        pump(0.05)
    pump(0.2)
    return get()


try:
    disp = os.environ.get("DISPLAY", "")
    if disp in ("", ":0", ":0.0") or os.environ.get("WAYLAND_DISPLAY"):
        check(False, "runs only on its own Xvfb display, not %r" % disp)
        finish()
    addr = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    if not addr or "/run/user/" in addr:
        # the login session's bus (or none given, which falls back to it): never used here
        check(False, "runs only under dbus-run-session, not on %r" % addr)
        finish()
    if owner():
        # the desktop's own screen saver: never touched
        check(False, "something already answers on org.freedesktop.ScreenSaver: not a private bus")
        finish()
    from bpss_slides import awake, show
    Gtk.MessageDialog.run = lambda self: Gtk.ResponseType.NO
    pump(0.5)
    win.run("new-slide")
    pump(0.2)

    # 1. start, then end with the keyboard's Esc path (st.end)
    log = fake()
    st = start_show()
    calls = wait_for(log, 1)
    check(st is not None and len(calls) == 1 and calls[0].startswith("Inhibit "), "starting the show asks to keep the screen awake: %s" % calls)
    who = calls[0].split(" ", 2)[2] if calls else ""
    check(who == "bpss-slides|Slideshow running", "as bpss-slides, \"Slideshow running\": %r" % who)
    check("audio" not in who.lower(), "the reason does not say audio")
    cookie = calls[0].split()[1] if calls else "?"
    pump(0.5)
    check(len(log()) == 1, "nothing more while the show runs")
    st.next()
    pump(0.2)
    st.end()
    calls = wait_for(log, 2)
    check(calls[1:] == ["UnInhibit %s" % cookie], "ending the show lets go of the same request: %s" % calls)
    pump(0.3)
    check(len(log()) == 2, "and only once")

    # 2. the show window closed by the window manager, not by ending the show
    log = fake()
    st = start_show()
    calls = wait_for(log, 1)
    check(len(calls) == 1 and calls[0].startswith("Inhibit "), "a second show asks again")
    cookie = calls[0].split()[1] if calls else "?"
    st.show_window.destroy()
    calls = wait_for(log, 2)
    check(calls[1:] == ["UnInhibit %s" % cookie], "closing the show window mid-show lets go: %s" % calls)
    st.end()
    pump(0.3)
    check(len(log()) == 2, "ending it afterwards sends nothing more")

    # 3. switching to Presenter View keeps holding
    log = fake()
    st = start_show()
    wait_for(log, 1)
    win.presenter_view(st)
    pump(0.5)
    calls = log()
    check(len(calls) == 1, "switching to Presenter View keeps the screen awake: %s" % calls)
    st.end()
    calls = wait_for(log, 2)
    check(len(calls) == 2 and calls[1].startswith("UnInhibit "), "ending from Presenter View lets go: %s" % calls)

    # 4. starting fails part way (an error after the window opened)
    log = fake()
    real = show.ShowWindow._set_cursor
    def broken(self):
        raise RuntimeError("crafted failure")
    show.ShowWindow._set_cursor = broken
    raised = False
    try:
        show.start(win, 0)
    except RuntimeError:
        raised = True
    show.ShowWindow._set_cursor = real
    calls = wait_for(log, 2)
    check(raised and len(calls) == 2 and calls[0].startswith("Inhibit ") and calls[1] == "UnInhibit " + calls[0].split()[1],
          "a show that fails to start lets go: %s" % calls)

    # 5. the show ends before a slow screen saver answers
    log = fake("slow")
    st = start_show()
    pump(0.2)
    st.end()
    calls = wait_for(log, 2, t=5.0)
    check(len(calls) == 2 and calls[1] == "UnInhibit " + calls[0].split()[1],
          "a request answered after the show ended is let go when the answer comes: %s" % calls)

    # 6. a screen saver that answers only on /ScreenSaver
    log = fake("short")
    st = start_show()
    calls = wait_for(log, 1)
    check(len(calls) == 1 and calls[0].startswith("Inhibit "), "the short path is tried too: %s" % calls)
    st.end()
    calls = wait_for(log, 2)
    check(len(calls) == 2 and calls[1].startswith("UnInhibit "), "and let go there: %s" % calls)

    # 7. the app quitting mid-show (what atexit runs)
    log = fake()
    st = start_show()
    calls = wait_for(log, 1)
    awake._release_all()
    calls = log()
    check(len(calls) == 2 and calls[1] == "UnInhibit " + calls[0].split()[1], "quitting the app lets go before it exits: %s" % calls)
    st.end()
    pump(0.3)
    check(len(log()) == 2, "nothing more after that")

    # 8. no screen saver at all: the show still runs
    for p in procs:
        p.terminate()
        p.wait()
    procs.clear()
    pump(0.3)
    st = start_show()
    pump(0.5)
    check(st is not None and not st.ended and st.show_window is not None, "with no screen saver on the bus the show still runs")
    st.end()
    pump(0.3)
except Exception:
    traceback.print_exc()
    FAILS.append("exception")
for p in procs:
    p.terminate()
finish()
