"""The release check (S13): fails a TokenVoice.app that would not work, or would not be what was
reviewed, on a Mac that has nothing but macOS.

    python3 -I scripts/release_check.py dist/TokenVoice.app
    python3 -I scripts/release_check.py --macho dist/TokenVoice.app   (lists the Mach-O files)
    python3 -I scripts/release_check.py --drop-rpaths dist/TokenVoice.app   (before signing)
    python3 -I scripts/release_check.py --release-build dist/TokenVoice.app   (before compiling)
    spctl -a -vv dist/TokenVoice.dmg 2>&1 | python3 -I scripts/release_check.py --gatekeeper

It fails when
  - a Mach-O file links, or looks up an rpath, outside the bundle, /usr/lib or /System;
  - the bundled Python's sys.path, run the way the app runs it, reaches outside the bundle;
  - the `tokenvoice` launcher next to it is missing, not executable or fails to run;
  - remote capture is on: the bundled Python reads REMOTE_HOSTS = True in tokenvoice/build.py (S19);
  - Sparkle's settings in Info.plist differ from packaging/Info.plist (the feed, the key, the daily
    automatic check, no system profile), or Sparkle.framework is missing or holds its XPC services (S14),
    or the app does not link Sparkle (a plain `swift build` leaves it out, S30);
  - the bundle holds _dev_keys.py (a leftover dev file of the license code S32 removed) or a test
    folder, or our code holds a test_*.py or conftest.py;
  - the signature does not verify (a file added or changed after signing: a later __pycache__);
  - an executable is signed with entitlements other than the reviewed ones in packaging/entitlements.
"""

from __future__ import annotations  # release.sh runs this on /usr/bin/python3, 3.9

import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MACHO_MAGIC = {b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"}
LINK_CMDS = {"LC_LOAD_DYLIB", "LC_LOAD_WEAK_DYLIB", "LC_REEXPORT_DYLIB", "LC_LAZY_LOAD_DYLIB",
             "LC_LOAD_UPWARD_DYLIB"}
SYSTEM = ("/usr/lib/", "/System/")
RUNTIME = "Contents/Resources/runtime"
PYTHON = f"{RUNTIME}/bin/python3"
LAUNCHER = f"{RUNTIME}/bin/tokenvoice"  # packaging/tokenvoice; ~/.local/bin/tokenvoice links to it
BUILD = "Contents/Resources/python/tokenvoice/build.py"
# The release's tokenvoice/build.py, in place of the repo's dev copy: remote capture stays out
# until M7 (D4, S19). Add a line here for each switch the repo's copy gains.
RELEASE_BUILD = '"""Written by scripts/release.sh: the release build (S19)."""\n\nREMOTE_HOSTS = False\n'
# Sparkle's settings (S14): the release's must be the template's. The dev build turns the automatic
# check off; --release-build turns it back on.
INFO_TEMPLATE = ROOT / "packaging" / "Info.plist"
UPDATE_KEYS = ("SUFeedURL", "SUPublicEDKey", "SUEnableAutomaticChecks", "SUScheduledCheckInterval",
               "SUEnableSystemProfiling")
SPARKLE = "Contents/Frameworks/Sparkle.framework"
# The reviewed entitlements of each signed executable; every other executable has none.
REVIEWED = {
    "Contents/MacOS/TokenVoice": ROOT / "packaging" / "entitlements" / "app.plist",
    f"{RUNTIME}/bin/python3.12": ROOT / "packaging" / "entitlements" / "python.plist",
}


def macho_files(bundle: Path) -> list[Path]:
    found = []
    for p in sorted(bundle.rglob("*")):
        if p.is_file() and not p.is_symlink():
            with p.open("rb") as f:
                head = f.read(8)
            # 0xcafebabe is also a Java class file; a fat Mach-O has a small arch count after it.
            if head[:4] in MACHO_MAGIC and not (head[:4] == b"\xca\xfe\xba\xbe" and int.from_bytes(head[4:], "big") > 30):
                found.append(p)
    return found


def _load_commands(path: Path) -> list[tuple[str, str]]:
    out = subprocess.run(["otool", "-l", str(path)], capture_output=True, text=True, check=True).stdout
    cmds, cmd = [], None
    for line in out.splitlines():
        parts = line.split()
        if parts[:1] == ["cmd"]:
            cmd = parts[1]
        elif cmd and parts[:1] in (["name"], ["path"]):
            cmds.append((cmd, line.split(None, 1)[1].rsplit(" (offset", 1)[0]))
            cmd = None
    return list(dict.fromkeys(cmds))  # one entry per arch otherwise


def _inside(path: str, bundle: Path) -> bool:
    return os.path.normpath(path).startswith(str(bundle) + "/")


def _allowed(target: str, bundle: Path, file: Path) -> bool:
    """A link into the system or the bundle; a loader- or executable-relative one must stay in the
    bundle once resolved (@executable_path from both executables: the app and the Python)."""
    if target.startswith("@rpath/"):
        return True  # each rpath is checked itself
    if target.startswith("@loader_path"):
        return _inside(str(file.parent) + target.removeprefix("@loader_path"), bundle)
    if target.startswith("@executable_path"):
        rest = target.removeprefix("@executable_path")
        return all(_inside(str(bundle / d) + rest, bundle) for d in ("Contents/MacOS", f"{RUNTIME}/bin"))
    return target.startswith(SYSTEM) or _inside(target, bundle)


def _foreign(bundle: Path, files: list[Path]):
    """(file, load command, target) for each link or rpath that leaves the bundle and the system."""
    for f in files:
        for cmd, target in _load_commands(f):
            if (cmd == "LC_RPATH" or cmd in LINK_CMDS) and not _allowed(target, bundle, f):
                yield f, cmd, target


def foreign_links(bundle: Path, files: list[Path] | None = None) -> list[tuple[str, str]]:
    files = macho_files(bundle) if files is None else files
    return [(str(f.relative_to(bundle)), f"rpath {t}" if cmd == "LC_RPATH" else t)
            for f, cmd, t in _foreign(bundle, files)]


def drop_foreign_rpaths(bundle: Path) -> list[tuple[str, str]]:
    """Deletes rpaths into the machine that built a file (Homebrew, the Swift toolchain); run before signing."""
    dropped = []
    for f, cmd, target in _foreign(bundle, macho_files(bundle)):
        if cmd == "LC_RPATH":
            subprocess.run(["install_name_tool", "-delete_rpath", target, str(f)], check=True, capture_output=True)
            dropped.append((str(f.relative_to(bundle)), target))
    return dropped


def _bare_env() -> dict[str, str]:
    return {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/")}


def daemon_env(bundle: Path) -> dict[str, str]:
    """The environment Supervisor gives tokenvoiced (app/Sources/TokenVoice/Supervisor.swift)."""
    return {**_bare_env(), "PYTHONPATH": str(bundle / "Contents" / "Resources" / "python"),
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1", "PYTHONSAFEPATH": "1"}


def outside(paths: list[str], bundle: Path) -> list[str]:
    return [p for p in paths if not _inside(p, bundle)]


def sys_path_escapes(python: Path, bundle: Path) -> list[str]:
    out = subprocess.run([str(python), "-c", "import sys, json; print(json.dumps(sys.path))"],
                         env=daemon_env(bundle), capture_output=True, text=True, check=True).stdout
    return outside(json.loads(out), bundle)


def launcher_problems(bundle: Path) -> list[str]:
    launcher = bundle / LAUNCHER
    if not launcher.is_file():
        return [f"no tokenvoice launcher at {LAUNCHER}"]
    if not os.access(launcher, os.X_OK):
        return ["the tokenvoice launcher is not executable"]
    r = subprocess.run([str(launcher), "--help"], env=_bare_env(), capture_output=True, text=True)
    return [] if r.returncode == 0 else [f"the tokenvoice launcher fails: `tokenvoice --help` exits {r.returncode}"]


def write_release_build(bundle: Path) -> None:
    (bundle / BUILD).write_text(RELEASE_BUILD)
    info = bundle / "Contents" / "Info.plist"
    if not info.is_file():
        return  # the check says so
    template = plistlib.loads(INFO_TEMPLATE.read_bytes())
    plist = plistlib.loads(info.read_bytes())
    info.write_bytes(plistlib.dumps({**plist, **{k: template[k] for k in UPDATE_KEYS}}))


def update_problems(bundle: Path) -> list[str]:
    """Sparkle as reviewed: the template's settings, and the framework without its XPC services."""
    info = bundle / "Contents" / "Info.plist"
    if not info.is_file():
        return ["no Contents/Info.plist"]
    template = plistlib.loads(INFO_TEMPLATE.read_bytes())
    plist = plistlib.loads(info.read_bytes())
    problems = [f"Info.plist {k} is {plist.get(k)!r}, not {template[k]!r}"
                for k in UPDATE_KEYS if plist.get(k) != template[k]]
    fw = bundle / SPARKLE
    if not fw.is_dir():
        problems.append(f"no Sparkle.framework in {fw.parent.relative_to(bundle)}")
    elif (fw / "XPCServices").is_symlink() or any(fw.glob("Versions/*/XPCServices")):
        problems.append("Sparkle.framework still holds XPCServices")
    return problems


def sparkle_link_problems(bundle: Path) -> list[str]:
    """A plain `swift build` compiles without Sparkle (S30): the release's app must link it."""
    exe = bundle / "Contents" / "MacOS" / "TokenVoice"
    if not exe.is_file():
        return [f"no {exe.relative_to(bundle)}"]
    links = [t for cmd, t in _load_commands(exe) if cmd in LINK_CMDS]
    if any("/Sparkle.framework/" in t for t in links):
        return []
    return [f"{exe.relative_to(bundle)} does not link Sparkle.framework"]


def build_problems(bundle: Path) -> list[str]:
    """The switch as tokenvoiced and the `tokenvoice` command import it, through the bundled Python."""
    r = subprocess.run([str(bundle / PYTHON), "-c", "from tokenvoice import build; print(build.REMOTE_HOSTS)"],
                       env=daemon_env(bundle), capture_output=True, text=True)
    if r.returncode != 0:
        return [f"tokenvoice.build does not load: {(r.stderr.strip().splitlines() or ['?'])[-1]}"]
    on = r.stdout.strip()
    return [] if on == "False" else [f"remote capture is on: tokenvoice/build.py has REMOTE_HOSTS = {on}"]


def forbidden_files(bundle: Path) -> list[str]:
    ours = bundle / "Contents" / "Resources" / "python"
    # Only in our code: torch imports its own test_case.py, and numpy ships a conftest.py.
    stray_test = lambda p: ours in p.parents and (p.name == "conftest.py" or
                                                   (p.name.startswith("test_") and p.suffix == ".py"))
    return sorted(str(p.relative_to(bundle)) for p in bundle.rglob("*")
                  if p.name == "_dev_keys.py" or (p.is_dir() and p.name in ("tests", "test")) or stray_test(p))


def gatekeeper_problems(spctl_output: str) -> list[str]:
    """`spctl -a -vv` accepts a merely signed file too: the release must say it is notarized."""
    sources = [line.split("=", 1)[1] for line in spctl_output.splitlines() if line.startswith("source=")]
    source = sources[0] if sources else "none"
    return [] if source == "Notarized Developer ID" else [f"Gatekeeper's source is not Notarized Developer ID: {source}"]


def signature_problems(bundle: Path) -> str:
    r = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], capture_output=True, text=True)
    return "" if r.returncode == 0 else r.stderr.strip()


def signed_entitlements(path: Path) -> dict | None:
    """The entitlements a file is signed with; None when it is not signed."""
    r = subprocess.run(["codesign", "-d", "--entitlements", "-", "--xml", str(path)], capture_output=True)
    if r.returncode != 0:
        return None
    return plistlib.loads(r.stdout) if r.stdout.strip() else {}


def entitlement_mismatches(signed: dict, reviewed: dict) -> list[str]:
    return ([f"+ {k}" for k in sorted(signed.keys() - reviewed.keys())]
            + [f"- {k}" for k in sorted(reviewed.keys() - signed.keys())]
            + [f"≠ {k}" for k in sorted(signed.keys() & reviewed.keys()) if signed[k] != reviewed[k]])


def is_executable(path: Path) -> bool:
    out = subprocess.run(["otool", "-hv", str(path)], capture_output=True, text=True).stdout
    return " EXECUTE " in out


def check(bundle: Path) -> list[str]:
    files = macho_files(bundle)
    problems = [f"{f} links {t}" for f, t in foreign_links(bundle, files)]
    python = bundle / PYTHON
    if not python.exists():
        problems.append(f"no bundled Python at {PYTHON}")
    else:
        problems += [f"sys.path reaches {p}" for p in sys_path_escapes(python, bundle)]
        problems += build_problems(bundle)
    problems += launcher_problems(bundle)
    problems += update_problems(bundle)
    problems += sparkle_link_problems(bundle)
    problems += [f"must not ship {p}" for p in forbidden_files(bundle)]
    if sig := signature_problems(bundle):
        problems.append(f"signature: {sig}")
    for f in files:
        rel = str(f.relative_to(bundle))
        if rel in REVIEWED or is_executable(f):
            reviewed = plistlib.loads(REVIEWED[rel].read_bytes()) if rel in REVIEWED else {}
            if (signed := signed_entitlements(f)) is None:
                problems.append(f"{rel} is not signed")
            else:
                problems += [f"{rel} entitlement {m}" for m in entitlement_mismatches(signed, reviewed)]
    return problems


if __name__ == "__main__":
    if sys.argv[1] == "--macho":  # release.sh signs these, deepest first
        bundle = Path(sys.argv[2]).resolve()
        print("\n".join(str(p) for p in sorted(macho_files(bundle), key=lambda p: -len(p.parts))))
        sys.exit(0)
    if sys.argv[1] == "--gatekeeper":  # release.sh, on spctl's output
        problems = gatekeeper_problems(sys.stdin.read())
        print("\n".join(problems))
        sys.exit(1 if problems else 0)
    if sys.argv[1] == "--release-build":  # release.sh, before compiling the .pyc files
        write_release_build(Path(sys.argv[2]).resolve())
        sys.exit(0)
    if sys.argv[1] == "--drop-rpaths":  # release.sh, before signing
        for f, t in drop_foreign_rpaths(Path(sys.argv[2]).resolve()):
            print(f"dropped rpath {t} from {f}")
        sys.exit(0)
    problems = check(Path(sys.argv[1]).resolve())
    print("\n".join(problems) if problems else "release check: ok")
    sys.exit(1 if problems else 0)
