"""What this copy of TokenVoice is built with (S19).

The repo's copy is the dev build's. scripts/release.sh writes the release's copy into the app
bundle, and the release check (scripts/release_check.py) refuses a bundle with the switch on.
Read it as `build.REMOTE_HOSTS` at call time, so tests can turn it off.
"""

# Remote capture: agents on a VPS speak on this Mac over `tokenvoice ssh` (D4). It stays out of
# the release until M7 finishes it. Off: no `tokenvoice ssh` or `tokenvoice remote` commands, and
# tokenvoiced reads no hosts.json, so a host token is refused like any wrong token and `/state`
# lists no hosts (the app then shows none).
REMOTE_HOSTS = True
