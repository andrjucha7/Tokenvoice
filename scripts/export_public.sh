#!/bin/bash
# Writes the public copy of TokenVoice (S30): the tracked tree at HEAD, without the private paths,
# as a new git repo with one commit by the public GitHub identity. It never pushes: the founder adds
# the remote and pushes (docs/release.md).
#
#   scripts/export_public.sh <dest>     <dest> must not exist or be empty
#
# The secret scan (scripts/scan_export.py) runs on the copy first; if it finds anything, nothing is
# written to <dest>. Uncommitted changes are not exported: commit first.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:-}"
[ -n "$DEST" ] || { echo "usage: scripts/export_public.sh <dest>" >&2; exit 2; }
# Private, decided by the founder 2026-12-05: research notes, spikes and the retired pricing page (Q7);
# the decision record, the product vision, the brainstorm, the build plan and the hive settings (Q10).
PRIVATE=(docs/research spikes docs/product/pricing.md docs/architecture/README.md docs/product/vision.md
         docs/product/brainstorm.md docs/BUILD-PLAN.md .hive.toml)
NAME="andrjucha7"
EMAIL="205398352+andrjucha7@users.noreply.github.com"

if [ -e "$DEST" ] && [ -n "$(ls -A "$DEST")" ]; then
  echo "export: $DEST is not empty; give a new or empty folder" >&2
  exit 1
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
COMMIT="$(git -C "$ROOT" rev-parse --short HEAD)"
git -C "$ROOT" archive --format=tar HEAD | tar -x -C "$STAGE"
# Removes them and turns every Markdown reference to them into plain text (scripts/export_links.py).
python3 -I "$ROOT/scripts/export_links.py" "$STAGE" "${PRIVATE[@]}"

echo "── secret scan of the export"
if ! python3 -I "$ROOT/scripts/scan_export.py" --repo "$ROOT" "$STAGE"; then
  echo "export: refused, the secret scan failed; nothing written to $DEST" >&2
  exit 1
fi

mkdir -p "$DEST"
cp -R "$STAGE/." "$DEST/"
VERSION="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$DEST/pyproject.toml" 2>/dev/null | head -1 || true)"
export GIT_AUTHOR_NAME="$NAME" GIT_AUTHOR_EMAIL="$EMAIL" GIT_COMMITTER_NAME="$NAME" GIT_COMMITTER_EMAIL="$EMAIL"
g() { git -C "$DEST" -c core.hooksPath=/dev/null -c commit.gpgsign=false -c init.defaultBranch=main "$@"; }
g init -q
g add -A
g commit -q -m "TokenVoice ${VERSION:-}" -m "The first public commit: a fresh history, exported from $COMMIT."

echo "── exported $(g ls-files | wc -l | tr -d ' ') files to $DEST as one commit by $NAME <$EMAIL>"
echo "   left out: ${PRIVATE[*]}"
echo "   no remote is set and nothing was uploaded: docs/release.md has the next steps"
