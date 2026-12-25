"""Engine and file tests for the security review fixes (SR-28 to SR-31): a password kept with the
presentation and its copies, protected files of any size, links that ask before they open, and
embedded fonts kept to this app. slides_core on PYTHONPATH."""
import io
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
T = tempfile.mkdtemp(prefix="slides-sr-")
os.environ["XDG_DATA_HOME"] = os.path.join(T, "data")
import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
import slides_core as d  # noqa: E402
from bpss_slides import crypt, packfolder, recovery  # noqa: E402

BLANK = os.path.join(HERE, "..", "share", "templates", "Blank.pptx")
FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    sys.stdout.flush()
    if not cond:
        FAILS.append(what)


# ---------------------------------------------------------------- SR-28 the password stays with the deck
deck = d.Presentation.open(BLANK)
other = d.Presentation.open(BLANK)
check(crypt.password_of(deck) is None, "SR-28: a presentation starts with no password")
crypt.set_password(deck, "pw-SR28")
check(crypt.password_of(deck) == "pw-SR28" and crypt.password_of(other) is None,
      "SR-28: the password belongs to its presentation only")
crypt.keep_passwords([deck])
check(crypt.password_of(deck) == "pw-SR28", "SR-28: an open presentation keeps its password")
crypt.keep_passwords([other])
check(crypt.password_of(deck) is None, "SR-28: a closed presentation's password is forgotten")
crypt.set_password(deck, "pw-SR28")
crypt.set_password(deck, "")
check(crypt.password_of(deck) is None, "SR-28: an empty password takes the protection off")

# Package into a Folder writes a protected deck protected, links still pointed at the copies
notes = os.path.join(T, "notes.txt")
open(notes, "w").write("linked")
src = io.BytesIO()
with zipfile.ZipFile(BLANK) as z, zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as w:
    for it in z.infolist():
        b = z.read(it.filename)
        if it.filename == "ppt/slides/_rels/slide1.xml.rels":
            b = b.replace(b"</Relationships>", b'<Relationship Id="rX" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                          b'relationships/hyperlink" Target="notes.txt" TargetMode="External"/></Relationships>')
        w.writestr(it, b)
pkg = src.getvalue()
out, copied, missing = packfolder.package(pkg, "Locked.pptx", os.path.join(T, "pack"), T, password="pw-SR28")
raw = open(out, "rb").read()
check(crypt.is_encrypted(raw), "SR-28: Package into a Folder protects a protected presentation")
plain = crypt.decrypt(raw, "pw-SR28")
tg = [t for _p, _r, t in packfolder.externals(plain)]
check(copied == ["notes.txt"] and any(t.endswith("Linked%20Files/notes.txt") for t in tg),
      "SR-28: and its links point at the copies inside it")
out2, _c, _m = packfolder.package(pkg, "Open.pptx", os.path.join(T, "pack2"), T)
check(zipfile.is_zipfile(out2), "SR-28: without a password the package is a plain .pptx")
check(not any(n.startswith(".") for n in os.listdir(os.path.join(T, "pack"))), "SR-28: no plain copy left beside it")


# AutoRecover protects the copy of a protected presentation
class FakeWin:
    def __init__(self, deck):
        self.deck, self.path = deck, None

    def title_text(self):
        return "Locked"


class FakeApp:
    settings = {}
    windows = []


rdeck = d.Presentation.open(BLANK)
crypt.set_password(rdeck, "pw-SR28")
rec = recovery.Recovery(FakeApp())
cid = rec.keep(FakeWin(rdeck))
raw = open(os.path.join(recovery.folder(), cid + ".pptx"), "rb").read()
check(crypt.is_encrypted(raw) and zipfile.is_zipfile(io.BytesIO(crypt.decrypt(raw, "pw-SR28"))),
      "SR-28: AutoRecover's copy of a protected presentation is protected with its password")
crypt.set_password(rdeck, None)
cid = rec.keep(FakeWin(rdeck))
check(zipfile.is_zipfile(os.path.join(recovery.folder(), cid + ".pptx")), "SR-28: an unprotected one's copy is plain")

# ---------------------------------------------------------------- SR-29 protected files of any size
from bpss_slides import cfb  # noqa: E402
import struct  # noqa: E402
big = os.urandom(9 * 1024 * 1024)            # past the 109 FAT sectors the header holds (6.8 MB)
cf = cfb.write({"Big": big, "Dir/small": b"tiny", "Mid": b"m" * 5000})
nfat, ndifat = struct.unpack_from("<I", cf, 44)[0], struct.unpack_from("<I", cf, 72)[0]
check(nfat > 109 and ndifat >= 1, "SR-29: a big compound file lists its FAT sectors in DIFAT sectors (%d FAT, %d DIFAT)" % (nfat, ndifat))
st = cfb.read(cf)
check(st.get("Big") == big and st.get("Dir/small") == b"tiny" and st.get("Mid") == b"m" * 5000,
      "SR-29: and reads back whole")
small = cfb.write({"A": b"a" * 100})
check(struct.unpack_from("<II", small, 68) == (cfb.END, 0), "SR-29: a small one has no DIFAT sectors")
buf = io.BytesIO()
with zipfile.ZipFile(BLANK) as z, zipfile.ZipFile(buf, "w") as w:
    for it in z.infolist():
        w.writestr(it, z.read(it.filename))
    w.writestr("ppt/media/big.bin", os.urandom(8 * 1024 * 1024))
pkg = buf.getvalue()
enc = crypt.encrypt(pkg, "pw-SR29", spin=1000)
check(crypt.is_encrypted(enc) and crypt.decrypt(enc, "pw-SR29") == pkg,
      "SR-29: a protected presentation of %.1f MB saves and opens again" % (len(pkg) / 1e6))
try:
    import olefile
    import msoffcrypto
except ImportError:
    olefile = msoffcrypto = None
if olefile is not None:
    o = olefile.OleFileIO(io.BytesIO(enc))
    check(o.exists("EncryptedPackage") and o.exists("EncryptionInfo"), "SR-29: olefile reads the big protected file")
    of = msoffcrypto.OfficeFile(io.BytesIO(enc))
    of.load_key(password="pw-SR29")
    plain = io.BytesIO()
    of.decrypt(plain, verify_integrity=True)
    check(plain.getvalue() == pkg, "SR-29: and msoffcrypto opens it with the password")
else:
    print("skip SR-29: olefile/msoffcrypto not installed, the big file isn't checked with them")


# one presentation AutoRecover can't copy doesn't stop it for the others
class BadDeck:
    modified, version = True, 7

    def to_bytes(self):
        raise ValueError("can't be copied")


good = d.Presentation.open(BLANK)
good.modified = True
bad_w, good_w = FakeWin(BadDeck()), FakeWin(good)
app2 = FakeApp()
app2.windows = [bad_w, good_w]
app2.settings = {"autorecover_minutes": 1}
rec2 = recovery.Recovery(app2)
rec2._kept[id(bad_w.deck)] = (None, None, 0.0)
rec2._kept[id(good)] = (None, None, 0.0)
try:
    again = rec2.tick()
    raised = False
except Exception:
    raised, again = True, False
check(not raised and again is True, "SR-29: AutoRecover keeps running when one copy fails")
check(rec2._kept[id(good)][0] is not None and os.path.exists(os.path.join(recovery.folder(), rec2._kept[id(good)][0] + ".pptx")),
      "SR-29: and still copies the other presentation")

# ---------------------------------------------------------------- SR-30 links ask before they open
from bpss_slides import links  # noqa: E402
base = os.path.join(T, "deckdir")
os.makedirs(os.path.join(base, "Linked Files"))
open(os.path.join(base, "notes.txt"), "w").write("beside the deck")
open(os.path.join(base, "Linked Files", "a b.txt"), "w").write("packaged")
elsewhere = os.path.join(T, "cwd")
os.makedirs(elsewhere)
open(os.path.join(elsewhere, "notes.txt"), "w").write("in the working folder")
os.chdir(elsewhere)
check(links.resolve("https://example.org/x", base) == ("web", "https://example.org/x") and
      links.resolve("HTTP://example.org", base)[0] == "web", "SR-30: http and https are web addresses")
check(links.resolve("notes.txt", base) == ("file", os.path.join(base, "notes.txt")),
      "SR-30: a relative link is found from the presentation's folder, not the working folder")
check(links.resolve("notes.txt", None) == ("file", None), "SR-30: with no folder a relative link points nowhere")
check(links.resolve("Linked%20Files/a%20b.txt", base) == ("file", os.path.join(base, "Linked Files", "a b.txt")),
      "SR-30: a link's %20 is a space")
check(links.resolve("../../Linked%20Files/a%20b.txt", base) == ("file", os.path.join(base, "Linked Files", "a b.txt")),
      "SR-30: a link Package into a Folder wrote is found beside the deck")
check(links.resolve("file:///etc/hosts", base) == ("file", "/etc/hosts") and links.resolve("/etc/hosts", base) == ("file", "/etc/hosts"),
      "SR-30: file addresses and full paths are files")
check(links.resolve("mailto:a@example.org", base)[0] == "other" and links.resolve("smb://host/share", base)[0] == "other"
      and links.resolve("file://host/share/x", base)[0] == "other", "SR-30: other addresses are other programs")

asks, shown, said = [], [], []
ANS = {"v": False}
links.ask = lambda parent, text, secondary, ok: (asks.append(text), ANS["v"])[1]
links._show = lambda parent, uri: shown.append(uri)


def opened(target, base_dir=base, answer=False):
    del asks[:], shown[:], said[:]
    ANS["v"] = answer
    r = links.open_target(None, target, base_dir, said.append)
    return r, len(asks), list(shown)


check(opened("https://example.org/") == (True, 0, ["https://example.org/"]), "SR-30: a web address opens without asking")
check(opened("notes.txt") == (False, 1, []), "SR-30: a file link asks first, and Cancel opens nothing")
r = opened("notes.txt", answer=True)
check(r[0] and r[2] == ["file://" + os.path.join(base, "notes.txt")], "SR-30: Open opens the file beside the presentation")
check(opened("notes.txt", base_dir=None) == (False, 0, []) and said, "SR-30: an unsaved presentation's relative link says why it can't open")
check(opened("missing.txt") == (False, 0, []) and said, "SR-30: a link to a file that isn't there says so")
check(opened("mailto:a@example.org") == (False, 1, []), "SR-30: a mail link asks first")
check(opened("smb://host/x", answer=True) == (True, 1, ["smb://host/x"]), "SR-30: and other addresses open when told to")
os.chdir(HERE)

# ---------------------------------------------------------------- SR-31 embedded fonts kept to this app
import subprocess  # noqa: E402
from bpss_slides import eot  # noqa: E402
FAKE_HOME = os.path.join(T, "home")
os.makedirs(FAKE_HOME)
os.environ["HOME"] = FAKE_HOME
eot.LEGACY_DIR = os.path.join(FAKE_HOME, ".local", "share", "fonts", "bpss-embedded")


def renamed(ttf, family):
    """The font with its family name changed (so that it is surely not installed)."""
    n = struct.unpack_from(">H", ttf, 4)[0]
    tables = {}
    for k in range(n):
        tag, _c, off, ln = struct.unpack_from(">4sIII", ttf, 12 + 16 * k)
        tables[tag] = ttf[off:off + ln]
    recs, strs = [], b""
    for nid, text in ((1, family), (2, "Regular"), (4, family), (6, family)):
        b = text.encode("utf-16-be")
        recs.append(struct.pack(">HHHHHH", 3, 1, 0x409, nid, len(b), len(strs)))
        strs += b
    tables[b"name"] = struct.pack(">HHH", 0, len(recs), 6 + 12 * len(recs)) + b"".join(recs) + strs
    tags = sorted(tables)
    out = bytearray(struct.pack(">IHHHH", 0x00010000, len(tags), 0, 0, 0))
    off = 12 + 16 * len(tags)
    body = b""
    for tag in tags:
        data = tables[tag] + b"\0" * ((4 - len(tables[tag]) % 4) % 4)
        out += struct.pack(">4sIII", tag, 0, off + len(body), len(tables[tag]))
        body += data
    return bytes(out) + body


mono = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
if os.path.exists(mono):
    face = renamed(open(mono, "rb").read(), "SRTestFace")
    fd = d.Presentation.open(BLANK)
    tb = fd.add_textbox(0, 50.0, 50.0, 600.0, 200.0, "iiii WWWW mmmm")
    fd.format_runs(0, tb, (0, 0), (0, 14), "font", "SRTestFace")
    fd.export_png(0, os.path.join(T, "before.png"), 800)
    path = eot.install_for_show(face, "../SRTestFace-r.ttf")
    eot.fonts_added()
    fd.reload_fonts()
    fd.export_png(0, os.path.join(T, "after.png"), 800)
    folder = eot.EMBED_DIR
    check(folder and os.path.dirname(path) == folder and not folder.startswith(FAKE_HOME),
          "SR-31: an embedded font goes in a folder of this process's, not the font folder at home")
    check(not os.path.exists(os.path.join(FAKE_HOME, ".local", "share", "fonts")), "SR-31: nothing is written to ~/.local/share/fonts")
    check(oct(os.stat(folder).st_mode & 0o777) == "0o700", "SR-31: the folder is this user's only")
    check(open(os.path.join(T, "before.png"), "rb").read() != open(os.path.join(T, "after.png"), "rb").read(),
          "SR-31: the engine draws with the embedded font")
    try:
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import PangoCairo
        fams = [f.get_name() for f in PangoCairo.FontMap.get_default().list_families()]
        check("SRTestFace" in fams, "SR-31: this process's fontconfig sees it")
    except (ImportError, ValueError):
        print("skip SR-31: PangoCairo not available")
    other = subprocess.run(["fc-list", ":family=SRTestFace"], capture_output=True, text=True).stdout.strip()
    check(other == "", "SR-31: other programs don't see it")
    os.makedirs(eot.LEGACY_DIR)
    open(os.path.join(eot.LEGACY_DIR, "Old-r.ttf"), "wb").write(b"x")
    eot.remove_installed()
    check(not os.path.exists(folder) and "BPSS_FONT_DIRS" not in os.environ and eot.EMBED_DIR is None,
          "SR-31: the folder goes when the app ends")
    check(not os.path.exists(eot.LEGACY_DIR), "SR-31: fonts an older version left at home are cleared")
else:
    print("skip SR-31: no DejaVu Sans Mono to test with")

# ---------------------------------------------------------------- SR-65 smaller items
# PDF export says when the file couldn't be written (a full disk) instead of reporting success
pdeck = d.Presentation.open(BLANK)
try:
    pdeck.export_pdf("/dev/full")
    check(False, "SR-65: a PDF written to a full device is an error")
except Exception as e:      # noqa: BLE001
    check(isinstance(e, OSError) or "rror" in str(e), "SR-65: a PDF written to a full device is an error: %r" % e)
try:
    pdeck.export_pdf(os.path.join(T, "no-such-folder", "x.pdf"))
    check(False, "SR-65: a PDF into a missing folder is an error")
except OSError:
    check(True, "SR-65: a PDF into a missing folder is an error (an OSError)")
good = os.path.join(T, "good.pdf")
pdeck.export_pdf(good)
check(open(good, "rb").read(5) == b"%PDF-" and not [n for n in os.listdir(T) if n.endswith(".part")],
      "SR-65: a PDF that can be written still is, with no temporary file left")

# Package into a Folder copies only what the deck uses, from where it may be copied
from xml.etree import ElementTree as ET  # noqa: E402
H65 = os.path.join(T, "home65")
deck_dir = os.path.join(H65, "Talks")
os.makedirs(os.path.join(H65, ".ssh"))
os.makedirs(os.path.join(H65, "Videos"))
os.makedirs(deck_dir)
open(os.path.join(H65, ".ssh", "id_rsa"), "w").write("private key")
open(os.path.join(H65, "secret.txt"), "w").write("not for the package")
open(os.path.join(H65, "Videos", "talk.mp4"), "wb").write(b"video")
open(os.path.join(deck_dir, "clip one&b #1.mp4"), "wb").write(b"clip")
open(os.path.join(deck_dir, "handout.txt"), "w").write("handout")
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def rel(rid, typ, target):
    return ('<Relationship Id="%s" Type="%s%s" Target="%s" TargetMode="External"/>' % (rid, R, typ, target)).encode()


extra = b"".join([
    rel("rA", "video", "file:///etc/passwd"),
    rel("rB", "hyperlink", "file://%s/secret.txt" % H65),
    rel("rC", "video", "clip%20one&amp;b%20%231.mp4"),
    rel("rD", "video", "file://%s/.ssh/id_rsa" % H65),
    rel("rE", "video", "file://%s/Videos/talk.mp4" % H65),
    rel("rF", "hyperlink", "handout.txt"),
    rel("rG", "hyperlink", "https://example.org/x"),
])
src = io.BytesIO()
with zipfile.ZipFile(BLANK) as z, zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as w:
    for it in z.infolist():
        b = z.read(it.filename)
        if it.filename == "ppt/slides/_rels/slide1.xml.rels":
            b = b.replace(b"</Relationships>", extra + b"</Relationships>")
        w.writestr(it, b)
keep_home = os.environ["HOME"]
os.environ["HOME"] = H65
skipped = []
dest65 = os.path.join(T, "pack65")
out65, copied65, missing65 = packfolder.package(src.getvalue(), "Talk.pptx", dest65, deck_dir, skipped=skipped)
os.environ["HOME"] = keep_home
check(sorted(copied65) == ["clip one&b #1.mp4", "handout.txt", "talk.mp4"],
      "SR-65: only linked media in scope and the deck folder's own files are copied: %r" % (copied65,))
check("/etc/passwd" in skipped and os.path.join(H65, ".ssh", "id_rsa") in skipped,
      "SR-65: /etc/passwd and ~/.ssh are never copied, and are reported: %r" % (skipped,))
check(not os.path.exists(os.path.join(dest65, packfolder.LINKS_DIR, "secret.txt")),
      "SR-65: a hyperlink to a file elsewhere in home is not copied")
with zipfile.ZipFile(out65) as z:
    for n in z.namelist():
        if n.endswith(".rels"):
            ET.fromstring(z.read(n))         # still well-formed XML
tg65 = {r: t for _p, r, t in packfolder.externals(out65)}
clip = packfolder.target_file(dest65, "ppt/slides/_rels/slide1.xml.rels", tg65["rC"])
check(clip and os.path.isfile(clip) and open(clip, "rb").read() == b"clip",
      "SR-65: a name with a space, & and # still leads to its copy: %r" % (tg65["rC"],))
check(tg65["rA"] == "file:///etc/passwd" and tg65["rG"] == "https://example.org/x",
      "SR-65: links not copied are left as they are")

# ---------------------------------------------------------------- SR-84 packaged links from the deck's folder
# PowerPoint and LibreOffice take a relative external target from the presentation's location
check(tg65["rC"] == "Linked%20Files/clip%20one%26b%20%231.mp4",
      "SR-84: a packaged link is written from the deck's folder: %r" % (tg65["rC"],))
p84 = packfolder.local_path(tg65["rC"], dest65)
check(p84 and os.path.isfile(p84) and links.resolve(tg65["rC"], dest65) == ("file", p84),
      "SR-84: and is found from there, by the package code and by the app's links")
# a deck packaged by an older version (../../Linked%20Files/... from the slide part) still works
old_dir = os.path.join(T, "old84")
os.makedirs(os.path.join(old_dir, "Linked Files"))
open(os.path.join(old_dir, "Linked Files", "a b.txt"), "w").write("old layout")
src84 = io.BytesIO()
with zipfile.ZipFile(BLANK) as z, zipfile.ZipFile(src84, "w", zipfile.ZIP_DEFLATED) as w:
    for it in z.infolist():
        b = z.read(it.filename)
        if it.filename == "ppt/slides/_rels/slide1.xml.rels":
            b = b.replace(b"</Relationships>", rel("rO", "video", "../../Linked%20Files/a%20b.txt") + b"</Relationships>")
        w.writestr(it, b)
out84, copied84, missing84 = packfolder.package(src84.getvalue(), "Again.pptx", os.path.join(T, "pack84"), old_dir)
t84 = {r: t for _p, r, t in packfolder.externals(out84)}
check(copied84 == ["a b.txt"] and not missing84 and t84["rO"] == "Linked%20Files/a%20b.txt",
      "SR-84: packaging a deck packaged the old way finds its files and rewrites the links: %r %r" % (copied84, t84))

print("FAILED: %d" % len(FAILS) if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
