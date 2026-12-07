#!/bin/bash
# Development loop: rebuilds TokenVoice.app, installs it over the copy in ~/Applications
# and restarts it, every time a source file changes. No manual delete or reinstall.
#
#   scripts/dev.sh          watch app/ and src/tokenvoice, rebuild on every save (Ctrl-C stops)
#   scripts/dev.sh --once   rebuild, install and restart once
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WATCH=("$ROOT/app/Sources" "$ROOT/app/Package.swift" "$ROOT/src/tokenvoice" "$ROOT/scripts/icon")

build() {
  echo "── $(date +%H:%M:%S) rebuilding"
  LOG="$(mktemp)"
  if "$ROOT/scripts/build_app.sh" --install >"$LOG" 2>&1; then
    echo "── restarted, watching for changes"
  else
    grep -E "error" "$LOG" | sort -u | head -20
    echo "── build failed (full log: $LOG), still running the previous version"
  fi
}

build
[ "${1:-}" = "--once" ] && exit 0

# Polls once a second: no fswatch needed. A marker file remembers the last build.
MARK="$(mktemp)"
while sleep 1; do
  CHANGED="$(find "${WATCH[@]}" -type f \( -name '*.swift' -o -name '*.py' \) -newer "$MARK" 2>/dev/null | head -1)"
  [ -z "$CHANGED" ] && continue
  sleep 0.5  # let an editor finish saving several files
  touch "$MARK"
  echo "── changed: ${CHANGED#$ROOT/}"
  build
done
