"""Sparkle 2 for the app (S14): the pinned release, fetched once and checked by its SHA-256.

    python3 -I scripts/sparkle.py --fetch <cache>          prints the folder that holds Sparkle.framework
    python3 -I scripts/sparkle.py --embed <app> <folder>   copies it into the app, without the XPC services
    python3 -I scripts/sparkle.py --probe <app> [<feed>]   asks the real Sparkle whether <app> is offered an
                                                           update; exit 0 = offered, 1 = none (prints why)

The release's tools (`bin/sign_update`, `bin/generate_keys`) sit next to the framework.
TokenVoice isn't sandboxed, so Sparkle installs through its Autoupdate helper and the XPC services
are left out: two signed helpers fewer, each of which would need its own entitlements.
"""

from __future__ import annotations  # build_app.sh runs this on /usr/bin/python3, 3.9

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = "2.10.1"
URL = f"https://github.com/sparkle-project/Sparkle/releases/download/{VERSION}/Sparkle-{VERSION}.tar.xz"
SHA256 = "1a856d2a9edb8e628de88121d7be04cf0e2167f8641650b78fca00b14244cf27"
PROBE = ROOT / "scripts" / "update_probe.swift"


def cache_dir() -> Path:
    """Shared with build_app.sh's work folder, outside iCloud Drive."""
    return Path(os.environ.get("TOKENVOICE_BUILD", Path.home() / ".local/share/tokenvoice/build")) / "sparkle"


def ensure(cache: Path) -> Path:
    """The unpacked release (Sparkle.framework, bin/), downloaded once. A wrong hash stops the build."""
    out = cache / VERSION
    if (out / "Sparkle.framework").is_dir():
        return out
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        archive = Path(tmp) / "sparkle.tar.xz"
        with urllib.request.urlopen(URL, timeout=120) as r, archive.open("wb") as f:
            shutil.copyfileobj(r, f)
        got = hashlib.sha256(archive.read_bytes()).hexdigest()
        if got != SHA256:
            sys.exit(f"Sparkle {VERSION}: SHA-256 {got}, expected {SHA256}")
        unpack = Path(tmp) / "x"
        unpack.mkdir()
        subprocess.run(["tar", "-xf", str(archive), "-C", str(unpack)], check=True)
        unpack.rename(out)
    return out


def embed(app: Path, folder: Path) -> Path:
    """Copies Sparkle.framework into <app>/Contents/Frameworks, keeping its symlinks, minus XPCServices."""
    dest = app / "Contents" / "Frameworks" / "Sparkle.framework"
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(folder / "Sparkle.framework", dest, symlinks=True)
    for p in [dest / "XPCServices", *(dest / "Versions").glob("*/XPCServices")]:
        if p.is_symlink():
            p.unlink()
        elif p.exists():
            shutil.rmtree(p)
    return dest


def build_probe(folder: Path, out: Path) -> Path:
    """Compiles scripts/update_probe.swift against the pinned framework."""
    exe = out / "update_probe"
    subprocess.run(["swiftc", "-O", str(PROBE), "-F", str(folder), "-framework", "Sparkle",
                    "-Xlinker", "-rpath", "-Xlinker", str(folder), "-o", str(exe)],
                   check=True, capture_output=True)
    return exe


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "--fetch":
        print(ensure(Path(sys.argv[2])))
    elif cmd == "--embed":
        print(embed(Path(sys.argv[2]), Path(sys.argv[3])))
    elif cmd == "--probe":  # the scripted check: is this (older) build offered the feed's newest entry?
        app = Path(sys.argv[2]).resolve()
        folder = ensure(cache_dir())
        with tempfile.TemporaryDirectory() as tmp:
            if len(sys.argv) > 3:  # another feed: probe a copy, the app stays as it is
                copy = Path(tmp) / app.name
                shutil.copytree(app / "Contents", copy / "Contents", symlinks=True,
                                ignore=shutil.ignore_patterns("Frameworks", "Resources", "_CodeSignature"))
                plist = plistlib.loads((copy / "Contents" / "Info.plist").read_bytes())
                (copy / "Contents" / "Info.plist").write_bytes(plistlib.dumps({**plist, "SUFeedURL": sys.argv[3]}))
                app = copy
            sys.exit(subprocess.run([str(build_probe(folder, Path(tmp))), str(app)]).returncode)
    else:
        sys.exit(__doc__)
