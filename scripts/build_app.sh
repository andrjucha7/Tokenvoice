#!/bin/bash
# Builds TokenVoice.app: the Swift menu bar app plus a copy of the Python sources,
# so tokenvoiced keeps running even if iCloud evicts the repo checkout.
#
#   scripts/build_app.sh            build only (into ~/.local/share/tokenvoice/build)
#   scripts/build_app.sh --install  also copy to ~/Applications and restart it there
#
# This is a dev build: remote capture stays on (src/tokenvoice/build.py) and Sparkle never checks for
# updates by itself (Check for Updates… still works). scripts/release.sh builds on it and turns both
# the other way in the release (S19, S14).
#
# Starting at login is the app's own setting (General → Start at login, SMAppService);
# this script installs no login agent, so that setting is the only thing that decides it.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ID="io.tokenvoice.TokenVoice"

# Build from a copy outside iCloud Drive: sync touches files in ~/Documents mid-build.
WORK="${TOKENVOICE_BUILD:-$HOME/.local/share/tokenvoice/build}"
mkdir -p "$WORK"
VERSION="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$ROOT/pyproject.toml" | head -1)"
# Sparkle 2 (S14), pinned by its SHA-256 in sparkle.py and linked from the app's Frameworks folder.
SPARKLE="$(TOKENVOICE_BUILD="$WORK" python3 -I "$ROOT/scripts/sparkle.py" --fetch "$WORK/sparkle")"
rsync -a --delete --exclude '.build' "$ROOT/app/" "$WORK/app/"
swift build -c release --package-path "$WORK/app" --product TokenVoice \
  -Xswiftc -F -Xswiftc "$SPARKLE" -Xlinker -rpath -Xlinker @executable_path/../Frameworks
BIN="$(swift build -c release --package-path "$WORK/app" --show-bin-path)/TokenVoice"
# Assemble and sign outside iCloud too: codesign rejects the xattrs it adds.
APP="$WORK/TokenVoice.app"

if [ -d "$APP" ]; then mv "$APP" "$(mktemp -d)/"; fi
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/python"
cp "$BIN" "$APP/Contents/MacOS/TokenVoice"
rsync -a --exclude '__pycache__' "$ROOT/src/tokenvoice" "$APP/Contents/Resources/python/"
# The adapters the launch refresh and `remote setup` copy out, at the paths integrations.py
# resolves from the bundled sources (Resources/hooks, Resources/integrations/pi).
mkdir -p "$APP/Contents/Resources/hooks" "$APP/Contents/Resources/integrations/pi"
cp "$ROOT/hooks/tokenvoice_hook.py" "$APP/Contents/Resources/hooks/"
cp "$ROOT/integrations/pi/tokenvoice.ts" "$APP/Contents/Resources/integrations/pi/"
python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
import tokenvoice.integrations as m
missing = [str(p) for p in (m.HOOK, m.PI_EXTENSION) if not p.is_file()]
sys.exit("bundle lacks " + ", ".join(missing) if missing else 0)
' "$APP/Contents/Resources/python"

# App icon, drawn by the same Logo.swift the menu bar uses.
swiftc -O "$WORK/app/Sources/TokenVoice/Logo.swift" "$ROOT/scripts/icon/main.swift" -o "$WORK/make_icon"
ICONSET="$(mktemp -d)/AppIcon.iconset"
"$WORK/make_icon" "$ICONSET" >/dev/null
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

# Info.plist: packaging/Info.plist with this version; a dev build checks for updates only when asked.
sed "s/__VERSION__/$VERSION/g" "$ROOT/packaging/Info.plist" > "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :SUEnableAutomaticChecks false" "$APP/Contents/Info.plist"

FW="$(python3 -I "$ROOT/scripts/sparkle.py" --embed "$APP" "$SPARKLE")"

xattr -cr "$APP"
# Inside out: Sparkle's helpers and the framework (its seal changed without the XPC services), then the app.
codesign --force --sign - "$FW/Versions/B/Autoupdate" "$FW/Versions/B/Updater.app" "$FW"
codesign --force --sign - "$APP"
codesign --verify "$APP"
echo "built $APP"

if [ "${1:-}" = "--install" ]; then
  # Retire the login agents earlier versions of this script installed: the one from before the
  # rename (AgentVoice) and TokenVoice's own, which started the app at every login whatever
  # the Start at login setting said. bootout also quits a copy the agent started.
  # com.github.andrjucha7.tokenvoice is the bundle id before S13 (and its login agent).
  for OLD_ID in "com.github.andrjucha7.agentvoice" "com.github.andrjucha7.tokenvoice" "$ID"; do
    launchctl bootout "gui/$(id -u)/$OLD_ID" 2>/dev/null || true
    OLD="$HOME/Library/LaunchAgents/$OLD_ID.plist"
    if [ -e "$OLD" ]; then mv "$OLD" "$(mktemp -d)/"; echo "retired $OLD"; fi
  done
  if [ -e "$HOME/Applications/AgentVoice.app" ]; then
    mv "$HOME/Applications/AgentVoice.app" "$(mktemp -d)/"; echo "retired AgentVoice.app"
  fi

  # Quit every running copy, the one in ~/Applications and any started from the build
  # folder ($APP, same bundle id), and wait for them to go before replacing the bundle.
  pkill -x TokenVoice 2>/dev/null || true
  for _ in $(seq 50); do
    pgrep -x TokenVoice >/dev/null || break
    sleep 0.1
  done

  DEST="$HOME/Applications/TokenVoice.app"
  mkdir -p "$HOME/Applications"
  if [ -d "$DEST" ]; then mv "$DEST" "$(mktemp -d)/"; fi
  cp -R "$APP" "$DEST"
  open "$DEST" --args --background   # a dev restart opens no window (AppDelegate.quietLaunch)
  echo "installed and started $DEST"
fi
