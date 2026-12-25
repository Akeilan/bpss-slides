"""Package into a folder (P4-02): the deck and the files it links to, together in one folder so
the lot can be carried on a stick and opened anywhere."""
import os
import re
import shutil
import zipfile

LINKS_DIR = "Linked Files"
# a rels target that points at a file on this computer, rather than a web address
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def _unxml(s):
    return (s.replace("&quot;", '"').replace("&apos;", "'").replace("&lt;", "<").replace("&gt;", ">")
            .replace("&amp;", "&"))


def _xml(s):
    return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def local_path(target, base_dir):
    """The file a relationship target points at on this computer, or None for a web address (or
    for a relative target when there is no folder to find it from)."""
    from urllib.parse import unquote
    t = (target or "").strip()
    if not t:
        return None
    if t.lower().startswith("file:///"):
        return unquote(t[7:])
    if t.lower().startswith("file://"):
        return unquote(t[5:])
    if _SCHEME.match(t):
        return None                      # http, https, mailto, ms-help and the like
    if t.startswith("#") or t.startswith("ppaction:"):
        return None
    t = t.replace("\\", "/")
    if t.startswith("/") or t.startswith("~"):
        return os.path.expanduser(t)
    if not base_dir:
        return None
    # a relative target is a URI reference: "Linked%20Files/a%20b.mp4" names "Linked Files/a b.mp4"
    return os.path.normpath(os.path.join(base_dir, unquote(t)))


def target_file(deck_dir, rels_part, target):
    """The file an external relationship of a packaged deck points at: a relative target is taken
    from the deck's folder; one written by older versions of Package into a Folder relative to its
    part (../../Linked%20Files/... from ppt/slides) is still found."""
    p = local_path(target, deck_dir)
    if p is None or os.path.exists(p) or not deck_dir or _SCHEME.match(target.strip()) or os.path.isabs(target):
        return p
    src_dir = os.path.dirname(os.path.dirname(rels_part or ""))          # ppt/slides/_rels/x.rels -> ppt/slides
    alt = local_path(target, os.path.join(deck_dir, src_dir))
    if alt and os.path.exists(alt) and _under(alt, deck_dir):
        return alt
    return p


# Relationship types whose external target is content the deck shows or plays (linked media,
# a linked picture, a linked object): these files are what a package is for. A hyperlink is only an
# address to go to.
_LINKED_CONTENT = ("/video", "/audio", "/media", "/image", "/oleObject", "/package")


def is_linked_content(rel_type):
    return (rel_type or "").endswith(_LINKED_CONTENT)


def _under(path, folder):
    folder = os.path.join(os.path.realpath(folder), "")
    return os.path.realpath(path).startswith(folder)


def in_scope(path, base_dir, linked_content=True):
    """Whether a file the deck names may be copied into a package (SR-65): a file in the deck's own
    folder, or (for linked media and objects) one in the person's home folder outside its hidden
    folders. Anything else (/etc/passwd, ~/.ssh/..., another person's files) is never copied just
    because a presentation names it."""
    if base_dir and os.path.realpath(base_dir) != "/" and _under(path, base_dir):
        return True
    if not linked_content:
        return False
    home = os.path.realpath(os.path.expanduser("~"))
    real = os.path.realpath(path)
    if home == "/" or not _under(real, home):
        return False
    return not any(c.startswith(".") for c in os.path.relpath(real, home).split(os.sep))


def externals(path, with_types=False):
    """Every external relationship of a .pptx (a path, or the package's bytes): (part, id, target),
    with the relationship type as a fourth item when asked. Targets are plain text (XML unescaped)."""
    import io
    out = []
    with zipfile.ZipFile(io.BytesIO(path) if isinstance(path, (bytes, bytearray)) else path) as z:
        for name in z.namelist():
            if not name.endswith(".rels"):
                continue
            xml = z.read(name).decode("utf-8", "replace")
            for m in re.finditer(r"<Relationship\b[^>]*>", xml):
                tag = m.group(0)
                if 'TargetMode="External"' not in tag:
                    continue
                rid = re.search(r'Id="([^"]+)"', tag)
                tgt = re.search(r'Target="([^"]*)"', tag)
                typ = re.search(r'Type="([^"]*)"', tag)
                if rid and tgt:
                    item = (name, rid.group(1), _unxml(tgt.group(1)))
                    out.append(item + ((typ.group(1) if typ else ""),) if with_types else item)
    return out


def package(deck_bytes, deck_name, dest, base_dir="", password=None, skipped=None):
    """Write the deck into `dest` with the files it uses beside it, and point the links at the
    copies; a deck with a password is written protected with it. Linked media and objects come along
    when they are in the deck's folder or the person's home folder; a hyperlink's file only when it
    is in the deck's own folder. Returns (the deck's path, the files copied, the links that could not
    be found); files named but not copied because of where they are go into `skipped`."""
    import io
    from urllib.parse import quote
    os.makedirs(dest, exist_ok=True)
    if not deck_name.lower().endswith((".pptx", ".ppsx", ".potx")):
        deck_name += ".pptx"
    out_deck = os.path.join(dest, deck_name)

    wanted = {}          # the file on this computer -> its name in the package
    missing = []
    for part, _rid, target, typ in externals(bytes(deck_bytes), with_types=True):
        p = target_file(base_dir, part, target)
        if p is None:
            continue
        content = is_linked_content(typ)
        if not os.path.isfile(p):
            if content or (base_dir and _under(p, base_dir)):
                missing.append(target)
            continue
        if not in_scope(p, base_dir, content):
            if content and skipped is not None and p not in skipped:
                skipped.append(p)
            continue
        if p not in wanted:
            name = os.path.basename(p)
            taken = set(wanted.values())
            stem, ext = os.path.splitext(name)
            n = 2
            while name in taken:
                name = "%s %d%s" % (stem, n, ext)
                n += 1
            wanted[p] = name

    copied = []
    if wanted:
        links = os.path.join(dest, LINKS_DIR)
        os.makedirs(links, exist_ok=True)
        for src, name in wanted.items():
            shutil.copy2(src, os.path.join(links, name))
            copied.append(name)

        # point every link at the copy beside the deck (in memory: the deck is written once, as it ends)
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(bytes(deck_bytes))) as z, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as w:
            for item in z.infolist():
                data = z.read(item.filename)
                if item.filename.endswith(".rels"):
                    xml = data.decode("utf-8", "replace")

                    def fix(m, base_dir=base_dir, part=item.filename):
                        tag = m.group(0)
                        if 'TargetMode="External"' not in tag:
                            return tag
                        tgt = re.search(r'Target="([^"]*)"', tag)
                        if not tgt:
                            return tag
                        p = target_file(base_dir, part, _unxml(tgt.group(1)))
                        if p is None or p not in wanted:
                            return tag
                        # a URI reference: every character a file name may hold that a URI may not
                        # (space, #, %, ?, & and the rest) is escaped, then the lot made XML-safe
                        rel = "%s/%s" % (quote(LINKS_DIR), quote(wanted[p]))
                        # relative to the deck's own folder, which is where PowerPoint and LibreOffice
                        # look for an external target (SR-84): not to the slide part inside the package
                        return tag[:tgt.start(1)] + _xml(rel) + tag[tgt.end(1):]
                    xml = re.sub(r"<Relationship\b[^>]*>", fix, xml)
                    data = xml.encode("utf-8")
                w.writestr(item, data)
        deck_bytes = buf.getvalue()

    if password:
        from . import crypt
        deck_bytes = crypt.encrypt(bytes(deck_bytes), password)
    from . import savefile
    savefile.write_atomic(out_deck, bytes(deck_bytes))
    return out_deck, sorted(copied), missing
