#!/bin/bash
# Presentations release checks, run on the release PC itself (Ubuntu 24.04; releases are 24.04
# only). Everything is relative to this repository; no chroots, no root.
#
#   tools/release.sh                  a fresh engine build (checked against engine/out, which is
#                                     what ships), the engine tests, the UI tests, the rename test,
#                                     the desktop-theme run and the command walk from source, the
#                                     launcher check, then the .deb (into ../build beside the suite's
#                                     other debs; OUT=... overrides)
#   INSTALLED_ONLY=1 tools/release.sh the rename, UI and theme tests against the installed package
#                                     (install the candidate first)
#   XD=<display>                      the Xvfb display to use (default 98; started if not running).
#                                     Tests never run on the desktop's own display.
#   UI_TESTS=... INST_TESTS=...       override the lists below
#
# Not run here, because it needs root or a throwaway 22.04/24.04 system that no longer exists
# (each is printed as SKIP):
#   - installing the .deb over the last folio-show and cleanly;
#   - X4-05, the suite's compare-release.sh against the app this replaces: it still installs into a
#     chroot (/srv/jammy). It runs only when that exists or X405=1 is set (with OLD_SRC, PREV).
#   - the Wayland pass (the suite's tests/wl.sh, on the installed package).
set -u
R="$(cd "$(dirname "$0")/.." && pwd)"
XD=${XD:-98}
[ "$XD" = 0 ] && { echo "XD=0 is the desktop's own display: use an Xvfb display" >&2; exit 1; }
OUT="${OUT:-$(dirname "$R")/build}"
V=$(sed -n 's/^Version: //p' "$R/packaging/DEBIAN/control")
UI_TESTS=${UI_TESTS:-ui_basic.py ui_more.py ui_anim.py ui_review.py ui_master.py ui_show2.py ui_objects.py ui_media.py ui_b3.py ui_ink_replay.py ui_backlog12.py ui_sr.py ui_awake.py}
INST_TESTS=${INST_TESTS:-ui_basic.py ui_review.py ui_master.py ui_show2.py ui_objects.py ui_media.py ui_b3.py ui_backlog12.py ui_sr.py}
mkdir -p "$OUT"
DISPLAY=:$XD xdpyinfo >/dev/null 2>&1 || { rm -f /tmp/.X$XD-lock /tmp/.X11-unix/X$XD
  setsid -f Xvfb :$XD -screen 0 1600x1000x24 -nolisten tcp </dev/null >/dev/null 2>&1; sleep 1; }
# the tests' windows, recordings and session bus are the Xvfb's own, never the desktop's
export DISPLAY=:$XD
unset WAYLAND_DISPLAY XDG_SESSION_TYPE
BUS=""
command -v dbus-run-session >/dev/null && BUS="dbus-run-session --"
F='^FAIL|UI all|UI FAILED|Traceback'

if [ -n "${INSTALLED_ONLY:-}" ]; then
  command -v bpss-slides >/dev/null || { echo "bpss-slides is not installed: install the candidate first" >&2; exit 1; }
  T="$(mktemp -d)"
  trap 'rm -rf "$T"' EXIT
  cp -r "$R/tests/." "$T/"
  echo "== installed: $(bpss-slides --version)"
  (cd "$T" && $BUS sh rename_test.sh installed 2>&1 | grep -E '^FAIL|RENAME|Traceback|--version')
  for u in $INST_TESTS; do
    echo "$u"
    (cd "$T" && UI_TIMEOUT=300 $BUS sh run_installed.sh "$T/$u" 2>&1 | grep -E "$F")
  done
  (cd "$T" && UI_TIMEOUT=1200 $BUS sh theme_run.sh run_installed.sh 2>&1 | grep -E "^-- |$F")
  echo "SKIP Wayland (Weston) pass: needs the suite's tests/wl.sh set up on this PC"
  exit 0
fi

echo "== engine (Rust): built fresh, and engine/out (what ships) must be that build"
[ -d /usr/lib/rust-1.97/bin ] && export PATH="/usr/lib/rust-1.97/bin:$PATH"
bash "$R/engine/build-jammy.sh" 2>&1 | grep -E "^error|Finished" | tail -3
NEW="$R/engine/target/release/libslides_core.so"
if [ ! -f "$NEW" ]; then
  echo "FAIL the engine did not build"
elif ! cmp -s "$NEW" "$R/engine/out/slides_core.so"; then
  echo "FAIL engine/out/slides_core.so is not the fresh build: copy $NEW there and commit it"
else
  echo "ok   engine/out/slides_core.so is the fresh build"
fi
LC_ALL=C grep -qa '/home/' "$R/engine/out/slides_core.so" && echo "FAIL the engine names /home/ folders (SR-50)"
echo "== engine tests"
for t in "$R"/tests/test_engine*.py; do
  echo "$(basename "$t"): $(cd "$R" && PYTHONPATH="$R/engine/out" python3 "$t" 2>&1 | grep -E '^FAIL|passed|FAILED')"
done
echo "== ui (source)"
for u in $UI_TESTS; do
  echo "$u"
  UI_TIMEOUT=300 $BUS sh "$R/tests/run_ui.sh" "$u" 2>&1 | grep -E "$F"
done
echo "== rename (source)"
$BUS sh "$R/tests/rename_test.sh" 2>&1 | grep -E '^FAIL|RENAME|Traceback'
echo "== themes (X2-01)"
UI_TIMEOUT=1200 $BUS sh "$R/tests/theme_run.sh" 2>&1 | grep -E "^-- |$F"
echo "== walk"
WALK="$(mktemp -d)/slides-command-walk.tsv"
WALK_OUT="$WALK" UI_TIMEOUT=900 timeout 950 $BUS sh "$R/tests/run_ui.sh" command_walk.py 2>&1 | grep -E 'WALK|Traceback|^  - '
[ -s "$WALK" ] && cp "$WALK" "$R/docs/command-walk.tsv"
echo "not available: $(grep -c NOT_YET "$R/docs/command-walk.tsv")"
echo "== launcher (SR-25)"
sh "$R/tests/launcher_test.sh"
echo "== deb"
sh "$R/build-deb.sh" "$OUT" >/dev/null && ls -la "$OUT/bpss-slides_${V}_amd64.deb"
echo "== X4-05: against the app it replaces"
if [ -d /srv/jammy ] || [ -n "${X405:-}" ]; then
  SUITE="${SUITE:-$(dirname "$R")/suite}"
  OLD_SRC=${OLD_SRC:?OLD_SRC: the source tree of the app it replaces} bash "$SUITE/tools/compare-release.sh" bpss-slides "$R" \
    "$OUT/bpss-slides_${V}_amd64.deb" ${PREV:-} || echo "X4-05 FAILED: this candidate shows less than the app it replaces"
else
  echo "SKIP X4-05 needs the suite's /srv/jammy chroot (set X405=1 to try anyway)"
fi
echo "== installed package"
echo "SKIP installing over the last folio-show and cleanly: needs root and a throwaway system"
echo "SKIP install the candidate, then: INSTALLED_ONLY=1 tools/release.sh"
echo "== release done"
exit 0
