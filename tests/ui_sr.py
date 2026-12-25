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
    # ------------------------------------------------------------ SR-30 links and objects ask first
    from bpss_slides import links, show
    from bpss_slides.review_ui import follow_link
    from bpss_slides.media_ui import MediaCommands
    lasks, lshown = [], []
    LANS = {"v": False}
    links.ask = lambda parent, text, secondary, ok: (lasks.append(text), LANS["v"])[1]
    links._show = lambda parent, uri: lshown.append(uri)
    deckdir = os.path.join(TMP, "deckdir")
    os.makedirs(deckdir)
    open(os.path.join(deckdir, "notes.txt"), "w").write("beside")
    win.path = os.path.join(deckdir, "Talk.pptx")
    follow_link(win, "notes.txt", win.go_slide)
    check(len(lasks) == 1 and not lshown, "SR-30: Ctrl+click on a file link in the editor asks first")
    LANS["v"] = True
    follow_link(win, "notes.txt", win.go_slide)
    check(lshown and lshown[-1].endswith("/deckdir/notes.txt"), "SR-30: and opens the file beside the presentation")
    del lasks[:], lshown[:]
    follow_link(win, "https://example.org/", win.go_slide)
    check(not lasks and lshown == ["https://example.org/"], "SR-30: a web link opens without asking")
    d = win.deck
    while d.slide_count() < 3:
        win.run("new-slide")
        pump(0.1)
    hs = d.add_shape(0, "rect", 40, 40, 200, 120)
    js = d.add_shape(0, "rect", 300, 40, 200, 120)
    d.set_shape_action(0, hs, "hover", "https://example.org/hover", None, False, False)
    d.set_shape_action(0, js, "hover", "slide:2", None, False, False)
    st = show.ShowState(win, 0, hidden_too=True)
    sw = show.ShowWindow(st)
    pump(0.4)
    aw, ah = sw.area.get_allocated_width(), sw.area.get_allocated_height()
    dw, dh = d.size()
    k = min(aw / dw, ah / dh)
    ox, oy = (aw - dw * k) / 2, (ah - dh * k) / 2
    del lasks[:], lshown[:]
    hov = sw.action_at(ox + 60 * k, oy + 60 * k, "hover")
    check(hov is not None and hov[1] == "https://example.org/hover", "SR-30: the show finds the mouse-over action")
    sw.perform(hov, hover=True)
    pump(0.1)
    check(not lasks and not lshown, "SR-30: passing the pointer over an object never opens an address")
    hov = sw.action_at(ox + 320 * k, oy + 60 * k, "hover")
    sw.perform(hov, hover=True)
    pump(0.2)
    check(st.index == 2, "SR-30: a mouse-over that goes to a slide still does")
    st.goto_slide(0)
    LANS["v"] = False
    sw.follow("notes.txt")
    check(len(lasks) == 1 and not lshown, "SR-30: a file link clicked in the show asks first")
    del lasks[:]
    sw.follow("https://example.org/click")
    check(not lasks and lshown == ["https://example.org/click"], "SR-30: a web link clicked in the show opens")
    st.end()
    pump(0.2)
    d.delete_shapes(0, [hs, js])
    win.path = None

    class ObjDeck:
        def embedded_info(self, i, sid):
            return ("Package", "ppt/embeddings/oleObject1.sh;x")

        def part_bytes(self, part):
            return b"#!/bin/sh\n"

    class ObjWin:
        deck, current = ObjDeck(), 0
        dialogs = win.dialogs
    del lasks[:]
    LANS["v"] = False
    real_show_uri = Gtk.show_uri_on_window
    opened = []
    Gtk.show_uri_on_window = lambda parent, uri, t: opened.append(uri)
    r = MediaCommands.open_object(ObjWin(), 1)
    check(r is None and len(lasks) == 1 and not opened, "SR-30: opening an embedded object asks first, and Cancel opens nothing")
    LANS["v"] = True
    r = MediaCommands.open_object(ObjWin(), 1)
    check(r and r.endswith("Embedded document.shx") and opened, "SR-30: Open writes the copy (a plain extension) and opens it")
    Gtk.show_uri_on_window = real_show_uri
    # ------------------------------------------------------------ SR-31 embedded fonts kept to this app
    import struct
    import subprocess
    from bpss_slides import eot
    mono = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
    if os.path.exists(mono):
        ttf = open(mono, "rb").read()
        n = struct.unpack_from(">H", ttf, 4)[0]
        tables = {}
        for k in range(n):
            tag, _c, off, ln = struct.unpack_from(">4sIII", ttf, 12 + 16 * k)
            tables[tag] = ttf[off:off + ln]
        recs, strs = [], b""
        for nid, text in ((1, "SRUiFace"), (2, "Regular"), (4, "SRUiFace"), (6, "SRUiFace")):
            b = text.encode("utf-16-be")
            recs.append(struct.pack(">HHHHHH", 3, 1, 0x409, nid, len(b), len(strs)))
            strs += b
        tables[b"name"] = struct.pack(">HHH", 0, len(recs), 6 + 12 * len(recs)) + b"".join(recs) + strs
        tags = sorted(tables)
        head = bytearray(struct.pack(">IHHHH", 0x00010000, len(tags), 0, 0, 0))
        body = b""
        for tag in tags:
            head += struct.pack(">4sIII", tag, 0, 12 + 16 * len(tags) + len(body), len(tables[tag]))
            body += tables[tag] + b"\0" * ((4 - len(tables[tag]) % 4) % 4)
        face = bytes(head) + body
        win.deck.set_embedded_fonts([("SRUiFace", [("regular", eot.make(face))])])
        home_fonts = os.path.join(os.path.expanduser("~"), ".local", "share", "fonts")
        had = os.path.exists(home_fonts)
        got = win.install_embedded_fonts()
        folder = eot.EMBED_DIR
        check(got == 1 and folder and os.listdir(folder), "SR-31: opening a presentation with an embedded font loads it")
        check(not folder.startswith(home_fonts) and os.path.exists(home_fonts) == had,
              "SR-31: into this app's own folder, not ~/.local/share/fonts")
        check(subprocess.run(["fc-list", ":family=SRUiFace"], capture_output=True, text=True).stdout.strip() == "",
              "SR-31: other programs don't see it")
        win.deck.set_embedded_fonts([])
    else:
        print("skip SR-31: no DejaVu Sans Mono to test with")
    # ------------------------------------------------------------ SR-60e the extension comes before "replace?"
    class FakeChooser:
        names, overwrite = [], []

        def __init__(self, **k):
            pass

        def set_do_overwrite_confirmation(self, v):
            FakeChooser.overwrite.append(v)

        def __getattr__(self, name):
            return lambda *a, **k: None

        def run(self):
            return Gtk.ResponseType.ACCEPT

        def get_filename(self):
            return FakeChooser.names.pop(0) if FakeChooser.names else None
    keep_fc = Gtk.FileChooserNative
    Gtk.FileChooserNative = FakeChooser
    try:
        d60 = os.path.join(TMP, "sr60")
        os.makedirs(d60)
        there = os.path.join(d60, "Quarterly.pptx")
        open(there, "wb").write(b"keep me")
        del asked[:]
        CONFIRM["answer"] = False
        FakeChooser.names[:] = [os.path.join(d60, "Quarterly")]       # typed without its extension
        r = win.act_save_as("pptx")
        check(True not in FakeChooser.overwrite, "SR-60e: the Save dialog's own replace question (about the name as typed) is off")
        check(len(asked) == 1 and "Quarterly.pptx" in asked[0][0],
              "SR-60e: the replace question names the file actually written (Quarterly.pptx)")
        check(not r and open(there, "rb").read() == b"keep me", "SR-60e: declining keeps the file there")
        del asked[:]
        CONFIRM["answer"] = True
        FakeChooser.names[:] = [os.path.join(d60, "Quarterly")]
        r = win.act_save_as("pptx")
        check(r and len(asked) == 1 and zipfile.is_zipfile(there), "SR-60e: Replace writes Quarterly.pptx")
        win.deck.modified = False
        del asked[:]
        open(os.path.join(d60, "Notes"), "wb").write(b"other file")
        FakeChooser.names[:] = [os.path.join(d60, "Notes")]
        r = win.act_save_as("pdf")
        check(r and not asked and open(os.path.join(d60, "Notes"), "rb").read() == b"other file"
              and os.path.exists(os.path.join(d60, "Notes.pdf")),
              "SR-60e: a different file named like the typed name is not asked about nor touched")
    finally:
        Gtk.FileChooserNative = keep_fc
        CONFIRM["answer"] = False
    # ------------------------------------------------------------ SR-65 the recording bar, Compress Media
    if shutil.which("ffmpeg") and os.environ.get("DISPLAY", "").startswith(":") and os.environ.get("DISPLAY") != ":0":
        inserted = []
        keep_ins = win.insert_media
        win.insert_media = lambda path, kind=None, *a, **k: inserted.append((path, kind))
        win.start_screen_recording()
        proc, bar, rec_path = win.screen_rec
        pump(2.5)
        bar.close()                                 # the window's own close button, not Stop
        pump(1.0)
        end = time.time() + 12
        while proc.poll() is None and time.time() < end:
            pump(0.2)
        check(proc.poll() is not None, "SR-65: closing the recording bar stops the recording")
        check(win.screen_rec is None and inserted and inserted[0][0] == rec_path and os.path.getsize(rec_path) > 0,
              "SR-65: and keeps it (put on the slide)")
        win.insert_media = keep_ins
        win.deiconify()
        pump(0.3)
    else:
        print("skip SR-65 recording: no ffmpeg or no private X display")
    from bpss_slides import media_ui
    fake_dir = os.path.join(TMP, "fakebin")
    os.makedirs(fake_dir)
    fake = os.path.join(fake_dir, "ffmpeg")
    open(fake, "w").write('#!/bin/sh\nfor a; do last="$a"; done\nprintf x > "$last"\nexit 1\n')
    os.chmod(fake, 0o755)
    video = b"\0\0\0\x18ftypmp42" + b"v" * 3000
    win.go_slide(0)
    vid = win.deck.add_media(0, "video", video, "mp4", media_ui.speaker_icon(), "SRClip", 10.0, 10.0, 100.0, 80.0)
    vparts = [p for p, _n in win.deck.media_parts() if p.endswith(".mp4")]
    keep_path_env = os.environ["PATH"]
    os.environ["PATH"] = fake_dir + os.pathsep + keep_path_env
    del infos[:]
    try:
        win.act_compress_media("standard")
    finally:
        os.environ["PATH"] = keep_path_env
    check(vparts and all(bytes(win.deck.part_bytes(p)) == video for p in vparts),
          "SR-65: Compress Media keeps the original when ffmpeg fails (even with a smaller file left behind)")
    check(infos and "couldn't be compressed" in infos[-1], "SR-65: and says so: %r" % (infos[-1:],))
    win.deck.delete_shapes(0, [vid])
except Exception:
    traceback.print_exc()
    FAILS.append("exception")
print("UI FAILED: %d" % len(FAILS) if FAILS else "UI all passed")
sys.stdout.flush()
win.deck.modified = False
os._exit(1 if FAILS else 0)
