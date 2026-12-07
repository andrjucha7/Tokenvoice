"""The Sparkle appcast and the Homebrew cask for a release (S14).

    python3 -I scripts/appcast.py make <version> "<sign_update output>" > appcast.xml
    uv run scripts/appcast.py verify appcast.xml dist/TokenVoice-<version>.dmg [<public key>]
    python3 -I scripts/appcast.py cask <version> <sha256 of the DMG> > tokenvoice.rb

The appcast holds one entry, the newest release: an older build needs nothing else. It is uploaded
as an asset of each GitHub release, so the app's feed (SUFeedURL) is the latest release's copy.
`sign_update` (Sparkle's tool, on the owner's Mac, with the key in the login keychain) prints the
`sparkle:edSignature="…" length="…"` line that `make` takes. `verify` checks that signature with
the public key in packaging/Info.plist, the one the app trusts.
"""

from __future__ import annotations  # publish.sh runs `make` and `cask` on /usr/bin/python3, 3.9

import base64
import email.utils
import plistlib
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import quoteattr

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/andrjucha7/TokenVoice"
FEED = f"{REPO}/releases/latest/download/appcast.xml"
INFO = ROOT / "packaging" / "Info.plist"
CASK = ROOT / "packaging" / "homebrew" / "tokenvoice.rb"
SPARKLE_NS = "http://www.andymatuschak.org/xml-namespaces/sparkle"
SIGN_LINE = re.compile(r'sparkle:edSignature="([A-Za-z0-9+/=]+)"\s+length="(\d+)"')


def tag(version: str) -> str:
    return f"v{version}"


def dmg_url(version: str) -> str:
    return f"{REPO}/releases/download/{tag(version)}/TokenVoice-{version}.dmg"


def _template() -> dict:
    return plistlib.loads(INFO.read_bytes())


def make(version: str, sign_line: str, url: str | None = None, date: str | None = None) -> str:
    """One appcast entry for <version>, from `sign_update`'s output for its DMG."""
    m = SIGN_LINE.search(sign_line)
    if not m:
        raise ValueError(f"not sign_update's output: {sign_line!r}")
    signature, length = m.groups()
    date = date or email.utils.formatdate(usegmt=True)
    min_os = _template()["LSMinimumSystemVersion"]
    return f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="{SPARKLE_NS}">
  <channel>
    <title>TokenVoice</title>
    <link>{REPO}</link>
    <item>
      <title>TokenVoice {version}</title>
      <pubDate>{date}</pubDate>
      <link>{REPO}/releases/tag/{tag(version)}</link>
      <sparkle:version>{version}</sparkle:version>
      <sparkle:shortVersionString>{version}</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>{min_os}</sparkle:minimumSystemVersion>
      <sparkle:fullReleaseNotesLink>{REPO}/releases/tag/{tag(version)}</sparkle:fullReleaseNotesLink>
      <enclosure url={quoteattr(url or dmg_url(version))} length="{length}" type="application/octet-stream" sparkle:edSignature="{signature}"/>
    </item>
  </channel>
</rss>
"""


def parse(xml: str) -> dict:
    item = ET.fromstring(xml).find("channel/item")
    enc = item.find("enclosure")
    s = f"{{{SPARKLE_NS}}}"
    return {"version": item.findtext(f"{s}version"), "short_version": item.findtext(f"{s}shortVersionString"),
            "minimum_system_version": item.findtext(f"{s}minimumSystemVersion"),
            "url": enc.get("url"), "length": int(enc.get("length")), "signature": enc.get(f"{s}edSignature")}


def verify(xml: str, dmg: Path, public_key: str | None = None) -> list[str]:
    """Problems with the entry for <dmg>: its length, and its EdDSA signature under the app's key."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    item = parse(xml)
    data = dmg.read_bytes()
    if item["length"] != len(data):
        return [f"the entry's length {item['length']} is not the DMG's {len(data)}"]
    key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key or _template()["SUPublicEDKey"]))
    try:
        key.verify(base64.b64decode(item["signature"]), data)
    except InvalidSignature:
        return ["the EdDSA signature does not match the DMG"]
    return []


def cask(version: str, sha256: str) -> str:
    """packaging/homebrew/tokenvoice.rb with this release's version and DMG hash, for the tap."""
    text = CASK.read_text()
    text = re.sub(r'^(\s*version )"[^"]*"', rf'\1"{version}"', text, count=1, flags=re.M)
    return re.sub(r'^(\s*sha256 )"[^"]*"', rf'\1"{sha256}"', text, count=1, flags=re.M)


if __name__ == "__main__":
    cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    if cmd == "make" and len(args) == 2:
        sys.stdout.write(make(*args))
    elif cmd == "verify" and len(args) in (2, 3):
        problems = verify(Path(args[0]).read_text(), Path(args[1]), *args[2:])
        print("\n".join(problems) if problems else "appcast: the EdDSA signature matches the DMG")
        sys.exit(1 if problems else 0)
    elif cmd == "cask" and len(args) == 2:
        sys.stdout.write(cask(*args))
    else:
        sys.exit(__doc__)
