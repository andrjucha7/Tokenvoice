#!/bin/bash
# Builds the release: dist/TokenVoice-<version>.dmg, signed with the Developer ID certificate under
# the hardened runtime, notarized and stapled, with its own Python so the Mac needs none.
#
#   scripts/release.sh           build, sign, check, notarize, staple, make the DMG
#   scripts/release.sh --check   stop after the release check: nothing goes to Apple
#
# Needs, on the owner's Mac: the Developer ID Application certificate in the login keychain and
# the notarization login saved as the Keychain profile below (`xcrun notarytool store-credentials`).
# TOKENVOICE_SIGN_IDENTITY picks a certificate when there is more than one.
# scripts/build_app.sh stays the fast, ad-hoc-signed dev build. scripts/publish.sh then puts the DMG
# and Sparkle's appcast on GitHub Releases (S14); there is no CI release.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IDENTITY="${TOKENVOICE_SIGN_IDENTITY:-Developer ID Application}"
PROFILE="tokenvoice-notary"
# python-build-standalone CPython for Apple Silicon (PyTorch ships no Intel macOS wheels since 2.3).
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20260408/cpython-3.12.13%2B20260408-aarch64-apple-darwin-install_only_stripped.tar.gz"
PY_SHA256="ac167e74961316ceabdbe4839f19aa6000c592b08e5a1fab4646cb225ede13d5"

# Work outside iCloud Drive: codesign rejects the xattrs sync adds.
WORK="${TOKENVOICE_RELEASE:-$HOME/.local/share/tokenvoice/release}"
mkdir -p "$WORK" "$ROOT/dist"
# Resolved: release_check.py prints resolved paths, and the signing step filters on them.
WORK="$(cd "$WORK" && pwd -P)"
# Leftovers of a run that failed half-way (a mount point still in use stays).
rmdir "$WORK"/py.* "$WORK"/dmg.* 2>/dev/null || true
step() { echo "── $*"; }
trap 'echo "release: failed at line $LINENO: $BASH_COMMAND" >&2' ERR

step "building the app"
TOKENVOICE_BUILD="$WORK" "$ROOT/scripts/build_app.sh" >/dev/null
APP="$WORK/TokenVoice.app"
VERSION="$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$APP/Contents/Info.plist")"
RES="$APP/Contents/Resources"
RT="$RES/runtime"

step "adding Python ($PY_SHA256)"
ARCHIVE="$WORK/$(basename "$PY_URL")"
[ -f "$ARCHIVE" ] || curl -fL --retry 3 -o "$ARCHIVE" "$PY_URL"
echo "$PY_SHA256  $ARCHIVE" | shasum -a 256 -c - >/dev/null
UNPACK="$(mktemp -d "$WORK/py.XXXXXX")"
tar -xzf "$ARCHIVE" -C "$UNPACK"
mv "$UNPACK/python" "$RT"
rmdir "$UNPACK"
PY="$RT/bin/python3"

step "installing the locked packages"
uv pip install --quiet --python "$PY" --break-system-packages --require-hashes --only-binary :all: \
  --no-deps -r "$ROOT/packaging/requirements.lock"

step "trimming what a release never runs"
SP="$RT/lib/python3.12"
# Tests, the IDE, Tk and the installers; scripts with this machine's paths in their shebangs.
find "$RT" -type d \( -name tests -o -name test \) -prune -exec rm -rf {} +
rm -rf "$SP/idlelib" "$SP/tkinter" "$SP/turtledemo" "$SP/ensurepip" "$SP/lib-dynload/_tkinter"*.so \
  "$SP/site-packages/pip" "$SP/site-packages"/pip-*.dist-info \
  "$RT/lib"/libtcl* "$RT/lib"/libtk* "$RT/lib"/tcl* "$RT/lib"/tk* "$RT/lib"/itcl* "$RT/lib"/thread* \
  "$RT/include" "$RT/share"
find "$RT/bin" -mindepth 1 ! -name python3 ! -name python3.12 -exec rm -rf {} +
# The `tokenvoice` command (the one above was pip's, with this machine's path in its shebang).
install -m 755 "$ROOT/packaging/tokenvoice" "$RT/bin/tokenvoice"

step "the release build: remote capture out (D4), Sparkle's daily check on (S14)"
python3 -I "$ROOT/scripts/release_check.py" --release-build "$APP"

step "compiling .pyc before signing (tokenvoiced writes none: PYTHONDONTWRITEBYTECODE)"
"$PY" -I -m compileall -q -j0 --invalidation-mode unchecked-hash "$SP" "$RES/python" >/dev/null

step "dropping rpaths into the build machine (Homebrew in wheels, the Swift toolchain)"
python3 -I "$ROOT/scripts/release_check.py" --drop-rpaths "$APP"

step "signing with \"$IDENTITY\""
sign() { codesign --force --options runtime --timestamp --sign "$IDENTITY" "$@"; }
xattr -cr "$APP"
# Inside out: the libraries and helpers in one batch, then Python and the app with their entitlements.
python3 -I "$ROOT/scripts/release_check.py" --macho "$APP" \
  | grep -vxF -e "$RT/bin/python3.12" -e "$APP/Contents/MacOS/TokenVoice" \
  | tr '\n' '\0' | xargs -0 -n 200 bash -c 'codesign --force --options runtime --timestamp --sign "$0" "$@"' "$IDENTITY"
# Sparkle (S14): its helper app and the framework as bundles, with no entitlements (not sandboxed).
FW="$APP/Contents/Frameworks/Sparkle.framework"
sign "$FW/Versions/B/Updater.app"
sign "$FW"
sign --entitlements "$ROOT/packaging/entitlements/python.plist" "$RT/bin/python3.12"
sign --entitlements "$ROOT/packaging/entitlements/app.plist" "$APP"

step "release check"
python3 -I "$ROOT/scripts/release_check.py" "$APP"
if [ "${1:-}" = "--check" ]; then echo "checked $APP (not notarized)"; exit 0; fi

# A first submission can sit "In Progress" at Apple for over an hour. Past the wait, the
# submission is still running: say how to follow it instead of asking for a log that doesn't exist.
notarize() {  # <file to submit> <file to staple>
  xcrun notarytool submit "$1" --keychain-profile "$PROFILE" --wait --timeout 1h | tee "$WORK/notary.log" || true
  grep -q "status: Accepted" "$WORK/notary.log" && return
  ID="$(awk '/^  id:/ {print $2; exit}' "$WORK/notary.log")"
  if [ -z "$ID" ]; then echo "the upload to Apple failed" >&2; exit 1; fi
  if grep -qE "status: (Invalid|Rejected)" "$WORK/notary.log"; then
    xcrun notarytool log "$ID" --keychain-profile "$PROFILE"
  else
    echo "still in progress at Apple: $ID" >&2
    echo "follow it with: xcrun notarytool info $ID --keychain-profile $PROFILE" >&2
    echo "once Accepted, run: xcrun stapler staple \"$2\", then carry on from the next step by hand;" >&2
    echo "don't rerun this script, it signs again and needs a new submission" >&2
  fi
  exit 1
}

step "notarizing the app"
ZIP="$WORK/TokenVoice.zip"
rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$ZIP"
notarize "$ZIP" "$APP"
xcrun stapler staple "$APP"

step "building the DMG"
DMG="$ROOT/dist/TokenVoice-$VERSION.dmg"
# Filled through a private mount point, not -srcfolder: that mounts at /Volumes/TokenVoice, and once
# the app has been opened from a mounted DMG macOS refuses writes to /Volumes/TokenVoice/TokenVoice.app.
RW="$WORK/TokenVoice-rw.dmg"
MNT="$(mktemp -d "$WORK/dmg.XXXXXX")"
rm -f "$RW" "$DMG"
hdiutil create -quiet -volname TokenVoice -fs APFS -size "$(( $(du -sm "$APP" | cut -f1) + 200 ))m" "$RW"
hdiutil attach -quiet -nobrowse -noautoopen -mountpoint "$MNT" "$RW"
ditto "$APP" "$MNT/TokenVoice.app"
ln -s /Applications "$MNT/Applications"
hdiutil detach -quiet "$MNT"
rmdir "$MNT"
hdiutil convert -quiet "$RW" -format ULFO -o "$DMG"
rm -f "$RW"
codesign --force --timestamp --sign "$IDENTITY" "$DMG"

step "notarizing the DMG"
notarize "$DMG" "$DMG"
xcrun stapler staple "$DMG"

step "Gatekeeper"
# spctl also accepts a file that is only signed: the check wants "source=Notarized Developer ID".
gatekeeper() { spctl -a -vv "$@" 2>&1 | tee /dev/stderr | python3 -I "$ROOT/scripts/release_check.py" --gatekeeper; }
gatekeeper -t install "$DMG"
gatekeeper "$APP"
xcrun stapler validate "$APP"
xcrun stapler validate "$DMG"
echo "built $DMG ($(du -h "$DMG" | cut -f1))"
