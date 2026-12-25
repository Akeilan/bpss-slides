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

print("FAILED: %d" % len(FAILS) if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
