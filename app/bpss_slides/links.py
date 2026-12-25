"""Following a link or opening an object from a presentation: web addresses (http, https) open
straight away; anything else a file can point at (a file on this computer, mail, another kind of
address, an embedded document) is said first and opens only when the person says so. A link given
relative to the presentation is found from the presentation's folder, never from wherever
Presentations happened to be started."""
import os
import re
from urllib.parse import unquote, urlsplit

from gi.repository import Gdk, GLib, Gtk

_SCHEME = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*):")
WEB = ("http", "https")


def deck_folder(win):
    """The folder of the presentation in this window, or None while it has never been saved."""
    p = getattr(win, "path", None) or getattr(win, "recovered_from", None) or getattr(win, "imported_from", None)
    return os.path.dirname(os.path.abspath(p)) if p else None


def resolve(target, base_dir):
    """What a link points at: ("web", uri) for http(s), ("file", path) for a file on this computer
    (None when it is relative and there is no folder to find it from), ("other", target) for any
    other address."""
    t = (target or "").strip()
    m = _SCHEME.match(t)
    if m and not (len(m.group(1)) == 1 and os.name == "nt"):       # C:\... is a path on Windows
        scheme = m.group(1).lower()
        if scheme in WEB:
            return "web", t
        if scheme == "file":
            u = urlsplit(t)
            path = unquote(u.path)
            if u.netloc and u.netloc.lower() != "localhost":
                return "other", t                                   # a file on another computer
            return "file", path
        return "other", t
    path = t.replace("\\", "/") if os.name != "nt" else t
    if path.startswith("~"):
        return "file", os.path.expanduser(path)
    if os.path.isabs(path):
        return "file", path
    if not base_dir:
        return "file", None
    plain = unquote(path)
    first = os.path.normpath(os.path.join(base_dir, plain))
    if not os.path.exists(first):
        # Package into a Folder before SR-84 wrote its links from the slide's part (../../Linked Files/...)
        alt = os.path.normpath(os.path.join(base_dir, "ppt", "slides", plain))
        if os.path.exists(alt) and alt.startswith(os.path.join(base_dir, "")):
            return "file", alt
    return "file", first


def ask(parent, text, secondary, ok_label):
    """Cancel or `ok_label`: True for the second. (Tests put their own answer here.)"""
    d = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.WARNING, text=text)
    d.format_secondary_text(secondary)
    d.add_button("Cancel", 2)
    d.add_button(ok_label, 1)
    d.set_default_response(2)
    d.set_keep_above(True)
    r = d.run()
    d.destroy()
    return r == 1


def _show(parent, uri):
    Gtk.show_uri_on_window(parent, uri, Gdk.CURRENT_TIME)


def open_target(parent, target, base_dir, say=None):
    """Open a link that isn't a place in the presentation. True when it was opened. `say` gets a
    message when it can't be."""
    kind, what = resolve(target, base_dir)
    try:
        if kind == "web":
            _show(parent, what)
            return True
        if kind == "file":
            if what is None:
                if say:
                    say("This link points at a file beside the presentation, but the presentation hasn't been "
                        "saved yet, so there's no folder to find it in.\n\n%s" % target)
                return False
            if not os.path.exists(what):
                if say:
                    say("The file this link points at isn't there.\n\n%s" % what)
                return False
            if not ask(parent, "This link opens a file on this computer:\n\n%s" % what,
                       "Files can hold harmful content. Open it only if you trust where the presentation "
                       "came from.", "Open"):
                return False
            _show(parent, GLib.filename_to_uri(os.path.abspath(what), None))
            return True
        if not ask(parent, "This link opens another program:\n\n%s" % what,
                   "Open it only if you trust where the presentation came from.", "Open"):
            return False
        _show(parent, what)
        return True
    except Exception as e:      # noqa: BLE001
        if say:
            say("This link can't be opened.\n\n%s" % e)
        return False

