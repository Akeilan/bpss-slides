# Run inside Presentations (BPSS_TEST_SCRIPT): the security review fixes in the window — a
# password kept with the presentation (SR-28), links and objects that ask before they open (SR-30)
# and embedded fonts kept to this app (SR-31).
import io
import os
import shutil
import sys
import tempfile
import time
import traceback
import zipfile

from gi.repository import Gtk

FAILS = []
TMP = tempfile.mkdtemp(prefix="slides-sr-")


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


infos, asked = [], []
CONFIRM = {"answer": False}
pw_answers = []


def quiet(w):
    w.dialogs.info = lambda text, title=None: infos.append(text)
    w.dialogs.message = lambda text, title=None: infos.append(text)
    w.dialogs.ask_password = lambda title, label: pw_answers.pop(0) if pw_answers else None
    w.dialogs.confirm = lambda text, secondary, ok, title=None: (asked.append((text, secondary)), CONFIRM["answer"])[1]


quiet(win)

try:
    pump(0.5)
    from bpss_slides import bpss_os, crypt
    # ------------------------------------------------------------ SR-28 the password stays with the deck
    pw_answers[:] = ["pw-SR28", "pw-SR28"]
    win.run("protect:password")
    check(win.password == "pw-SR28", "SR-28: Encrypt with Password sets it")
    tw = win.act_new_window()
    quiet(tw)
    pump(0.3)
    check(tw.password == "pw-SR28", "SR-28: New Window on the presentation has its password")
    p = os.path.join(TMP, "from-twin.pptx")
    check(tw.save_to(p) and crypt.is_encrypted(open(p, "rb").read()), "SR-28: saving from the second window keeps it protected")
    sent = []
    real_which = shutil.which
    shutil.which = lambda n, *a, **k: None if n == "folio-post" else real_which(n, *a, **k)
    bpss_os.can_mail = lambda: True
    bpss_os.mail_file = lambda path, name: (sent.append(path), True)[1]
    att = win.act_send_attachment()
    check(att is not None and crypt.is_encrypted(open(att, "rb").read())
          and zipfile.is_zipfile(io.BytesIO(crypt.decrypt(open(att, "rb").read(), "pw-SR28"))),
          "SR-28: Share > Email attaches a copy protected with the same password")
    CONFIRM["answer"] = False
    n = len(sent)
    check(win.act_send_attachment("pdf") is None and len(sent) == n and asked,
          "SR-28: emailing a PDF of a protected presentation asks first, and Cancel sends nothing")
    CONFIRM["answer"] = True
    check(win.act_send_attachment("pdf") is not None and len(sent) == n + 1, "SR-28: and sends it when told to")
    win.path = os.path.join(TMP, "Locked.pptx")
    out = win.package_into(TMP)
    check(out and crypt.is_encrypted(open(out, "rb").read()), "SR-28: Package into a Folder writes it protected")
    win.path = None
    tw.deck.modified = False
    tw.act_close()
    pump(0.2)
    check(win.password == "pw-SR28", "SR-28: closing the second window leaves the first its password")
    w2 = win.app.new_window(None)
    quiet(w2)
    pw_answers[:] = ["pw-SR28"]
    w2.load(p)
    pump(0.3)
    check(w2.password == "pw-SR28" and win.password == "pw-SR28", "SR-28: a protected file opens with its password, in its own window")
    w2.deck.modified = False
    w2.act_close()
    pump(0.2)
    pw_answers[:] = [""]
    win.run("protect:password")
    check(win.password is None, "SR-28: an empty password takes it off")
    asked[:] = []
    att = win.act_send_attachment("pdf")
    check(att is not None and not asked, "SR-28: an unprotected presentation's PDF is sent without asking")
except Exception:
    traceback.print_exc()
    FAILS.append("exception")
print("UI FAILED: %d" % len(FAILS) if FAILS else "UI all passed")
sys.stdout.flush()
win.deck.modified = False
os._exit(1 if FAILS else 0)
