#!/bin/sh
# SR-25: the launcher must not import modules from the folder it is started in. A folder holding a
# planted gi.py and bpss_slides/ is the working folder; the launcher, pointed at the source tree,
# must still start the real app (--version) and never run the planted code.
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$(cd "$HERE/../app" && pwd)"
T="$(mktemp -d)"
rc=0
sed "s#/usr/lib/bpss-slides#$APP#; s#/usr/share/bpss-slides#$HERE/../share#" \
  "$HERE/../packaging/root/usr/bin/bpss-slides" > "$T/launcher"
mkdir -p "$T/cwd/bpss_slides"
printf 'import sys\nprint("PLANTED gi")\nsys.exit(3)\n' > "$T/cwd/gi.py"
printf 'print("PLANTED package")\n' > "$T/cwd/bpss_slides/__init__.py"
printf 'print("PLANTED main")\n' > "$T/cwd/bpss_slides/__main__.py"
out=$(cd "$T/cwd" && sh "$T/launcher" --version 2>&1)
echo "$out" | grep -q PLANTED && { echo "FAIL a module from the working folder was run: $out"; rc=1; } \
  || echo "ok   no module taken from the working folder"
echo "$out" | grep -q "^Presentations " && echo "ok   the real app started ($out)" \
  || { echo "FAIL the app did not start: $out"; rc=1; }
out=$(cd "$T/cwd" && PYTHONSAFEPATH=1 sh "$T/launcher" --version 2>&1)
echo "$out" | grep -q "^Presentations " && echo "ok   and with PYTHONSAFEPATH set" || { echo "FAIL with PYTHONSAFEPATH: $out"; rc=1; }
rm -rf "$T"
exit $rc
