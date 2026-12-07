#!/bin/bash
# Publishes the release scripts/release.sh built (S14): a GitHub release v<version> on the public
# repo with the DMG and Sparkle's appcast.xml, and the Homebrew cask for the tap.
#
#   scripts/publish.sh            sign for Sparkle, write and check the appcast, upload, print the cask
#   scripts/publish.sh --dry-run  everything but the upload
#
# Needs, on the owner's Mac: dist/TokenVoice-<version>.dmg from scripts/release.sh (the version is
# pyproject.toml's), Sparkle's EdDSA key in the login keychain (Sparkle's generate_keys put it there;
# sign_update asks the keychain for it, this script never reads it), and `gh` signed in.
# The appcast's signature is checked against SUPublicEDKey in packaging/Info.plist before anything
# goes up, so a DMG the app would refuse is never published.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO="andrjucha7/TokenVoice"
VERSION="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$ROOT/pyproject.toml" | head -1)"
DMG="$ROOT/dist/TokenVoice-$VERSION.dmg"
OUT="$ROOT/dist/release-$VERSION"
WORK="${TOKENVOICE_RELEASE:-$HOME/.local/share/tokenvoice/release}"
step() { echo "── $*"; }
trap 'echo "publish: failed at line $LINENO: $BASH_COMMAND" >&2' ERR

[ -f "$DMG" ] || { echo "no $DMG: run scripts/release.sh first" >&2; exit 1; }
mkdir -p "$OUT"
SPARKLE="$(python3 -I "$ROOT/scripts/sparkle.py" --fetch "$WORK/sparkle")"

step "signing the DMG for Sparkle (sign_update, key from the login keychain)"
LINE="$("$SPARKLE/bin/sign_update" "$DMG")"
python3 -I "$ROOT/scripts/appcast.py" make "$VERSION" "$LINE" > "$OUT/appcast.xml"

step "checking the appcast's signature with the app's public key"
uv run --project "$ROOT" python "$ROOT/scripts/appcast.py" verify "$OUT/appcast.xml" "$DMG"

step "the cask for the tap"
SHA="$(shasum -a 256 "$DMG" | cut -d' ' -f1)"
python3 -I "$ROOT/scripts/appcast.py" cask "$VERSION" "$SHA" > "$OUT/tokenvoice.rb"

if [ "${1:-}" = "--dry-run" ]; then
  echo "dry run: $OUT holds appcast.xml and tokenvoice.rb; nothing uploaded"
  exit 0
fi

# Sparkle and brew download without a login: a release on a private repo would reach nobody.
# Until S30 makes it public, $REPO is still the private repo.
VISIBILITY="$(gh repo view "$REPO" --json visibility --jq .visibility)"
[ "$VISIBILITY" = "PUBLIC" ] || { echo "$REPO is $VISIBILITY, not public: nothing uploaded" >&2; exit 1; }

step "GitHub release v$VERSION on $REPO"
gh release create "v$VERSION" "$DMG" "$OUT/appcast.xml" --repo "$REPO" \
  --title "TokenVoice $VERSION" --notes "TokenVoice $VERSION for Apple Silicon Macs (macOS 14 or later)."
echo "published v$VERSION. Next: copy $OUT/tokenvoice.rb to the tap (packaging/homebrew/README.md)"
