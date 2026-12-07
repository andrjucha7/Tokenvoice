"""S14: updates through Sparkle 2 from GitHub Releases, and the Homebrew cask.

The app's Info.plist (packaging/Info.plist) holds Sparkle's settings; scripts/appcast.py writes and
checks the appcast; scripts/sparkle.py fetches the pinned Sparkle; scripts/update_probe.swift asks the
real Sparkle framework whether a build is offered an update; packaging/homebrew/tokenvoice.rb is the
cask template for the tap."""

import base64
import http.server
import importlib.util
import plistlib
import shutil
import subprocess
import threading
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ROOT = Path(__file__).resolve().parent.parent
INFO = ROOT / "packaging" / "Info.plist"
FEED = "https://github.com/andrjucha7/TokenVoice/releases/latest/download/appcast.xml"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


appcast = load("appcast")
sparkle = load("sparkle")
rc = load("release_check")


def info() -> dict:
    return plistlib.loads(INFO.read_bytes())


# ---------- the app's Sparkle settings ----------

def test_the_update_check_sends_no_system_profile():
    """D24: Sparkle's check stays, with the system profile off; nothing else is sent."""
    plist = info()
    assert plist["SUEnableSystemProfiling"] is False
    assert "SUSendProfileInfo" not in plist  # Sparkle 1's name for the same thing


def test_the_feed_is_the_appcast_of_the_latest_github_release():
    assert info()["SUFeedURL"] == FEED == appcast.FEED


def test_updates_are_checked_automatically_and_must_be_signed():
    plist = info()
    assert plist["SUEnableAutomaticChecks"] is True
    assert plist["SUScheduledCheckInterval"] == 86400
    assert len(base64.b64decode(plist["SUPublicEDKey"], validate=True)) == 32


def test_the_version_comes_from_pyproject():
    plist = info()
    assert plist["CFBundleShortVersionString"] == plist["CFBundleVersion"] == "__VERSION__"
    assert plist["CFBundleIdentifier"] == "io.tokenvoice.TokenVoice"


# ---------- the release check ----------

def bundle_with(tmp_path: Path, **changes) -> Path:
    a = tmp_path / "T.app"
    (a / "Contents" / "Frameworks" / "Sparkle.framework" / "Versions" / "B").mkdir(parents=True)
    plist = {**info(), **changes}
    plist = {k: v for k, v in plist.items() if v is not None}
    (a / "Contents" / "Info.plist").write_bytes(plistlib.dumps(plist))
    return a


def test_a_release_with_the_template_update_settings_passes(tmp_path):
    assert rc.update_problems(bundle_with(tmp_path)) == []


def test_a_release_that_sends_the_system_profile_is_caught(tmp_path):
    assert rc.update_problems(bundle_with(tmp_path, SUEnableSystemProfiling=True)) == [
        "Info.plist SUEnableSystemProfiling is True, not False"]


def test_a_release_without_the_feed_key_or_sparkle_is_caught(tmp_path):
    a = bundle_with(tmp_path, SUPublicEDKey=None, SUFeedURL="https://example.com/appcast.xml")
    shutil.rmtree(a / "Contents" / "Frameworks")
    assert sorted(rc.update_problems(a)) == [
        "Info.plist SUFeedURL is 'https://example.com/appcast.xml', not " + repr(FEED),
        "Info.plist SUPublicEDKey is None, not " + repr(info()["SUPublicEDKey"]),
        "no Sparkle.framework in Contents/Frameworks",
    ]


def test_a_release_with_sparkles_xpc_services_is_caught(tmp_path):
    """TokenVoice isn't sandboxed: Sparkle installs through Autoupdate, and the XPC services
    would be two more signed helpers nobody reviewed."""
    a = bundle_with(tmp_path)
    (a / "Contents" / "Frameworks" / "Sparkle.framework" / "Versions" / "B" / "XPCServices").mkdir()
    assert rc.update_problems(a) == ["Sparkle.framework still holds XPCServices"]


def test_the_release_build_turns_the_automatic_check_on(tmp_path):
    """The dev build (build_app.sh) never checks by itself; the release does."""
    a = bundle_with(tmp_path, SUEnableAutomaticChecks=False)
    (a / "Contents" / "Resources" / "python" / "tokenvoice").mkdir(parents=True)
    assert rc.update_problems(a) == ["Info.plist SUEnableAutomaticChecks is False, not True"]
    rc.write_release_build(a)
    assert rc.update_problems(a) == []


def test_the_dev_build_script_turns_the_automatic_check_off():
    text = (ROOT / "scripts" / "build_app.sh").read_text()
    assert "Set :SUEnableAutomaticChecks false" in text
    assert "packaging/Info.plist" in text


# ---------- Sparkle itself ----------

def test_sparkle_is_pinned_by_hash(tmp_path, monkeypatch):
    archive = tmp_path / "fake.tar.xz"
    archive.write_bytes(b"not sparkle")
    monkeypatch.setattr(sparkle, "URL", archive.as_uri())
    with pytest.raises(SystemExit, match="SHA-256"):
        sparkle.ensure(tmp_path / "cache")
    assert not (tmp_path / "cache" / sparkle.VERSION).exists()


def test_embedding_leaves_out_the_xpc_services(tmp_path):
    src = tmp_path / "s" / "Sparkle.framework"
    (src / "Versions" / "B" / "XPCServices" / "Installer.xpc").mkdir(parents=True)
    (src / "Versions" / "B" / "Sparkle").write_text("bin")
    (src / "Versions" / "Current").symlink_to("B")
    (src / "XPCServices").symlink_to("Versions/Current/XPCServices")
    (src / "Sparkle").symlink_to("Versions/Current/Sparkle")
    a = tmp_path / "T.app"
    sparkle.embed(a, src.parent)
    fw = a / "Contents" / "Frameworks" / "Sparkle.framework"
    assert (fw / "Sparkle").read_text() == "bin"
    assert not (fw / "Versions" / "B" / "XPCServices").exists()
    assert not (fw / "XPCServices").is_symlink()


# ---------- the appcast ----------

def keypair() -> tuple[Ed25519PrivateKey, str]:
    """A throwaway key for the test, never the release's."""
    k = Ed25519PrivateKey.generate()
    return k, base64.b64encode(k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()


def signed_appcast(tmp_path: Path, version: str = "0.2.0", url: str | None = None):
    key, public = keypair()
    dmg = tmp_path / f"TokenVoice-{version}.dmg"
    dmg.write_bytes(b"a disk image" * 100)
    sig = base64.b64encode(key.sign(dmg.read_bytes())).decode()
    line = f'sparkle:edSignature="{sig}" length="{dmg.stat().st_size}"'
    xml = appcast.make(version, line, url=url)
    return xml, dmg, public


def test_the_appcast_entry_carries_a_valid_eddsa_signature(tmp_path):
    xml, dmg, public = signed_appcast(tmp_path)
    assert appcast.verify(xml, dmg, public) == []


def test_a_changed_dmg_or_another_key_fails_the_signature(tmp_path):
    xml, dmg, public = signed_appcast(tmp_path)
    _, other = keypair()
    assert appcast.verify(xml, dmg, other) == ["the EdDSA signature does not match the DMG"]
    dmg.write_bytes(dmg.read_bytes()[:-1] + b"!")
    assert appcast.verify(xml, dmg, public) == ["the EdDSA signature does not match the DMG"]
    dmg.write_bytes(dmg.read_bytes() + b"more")
    assert "length" in appcast.verify(xml, dmg, public)[0]


def test_the_appcast_points_at_the_release_dmg(tmp_path):
    xml, _, _ = signed_appcast(tmp_path, "1.2.3")
    item = appcast.parse(xml)
    assert item["url"] == "https://github.com/andrjucha7/TokenVoice/releases/download/v1.2.3/TokenVoice-1.2.3.dmg"
    assert item["version"] == item["short_version"] == "1.2.3"
    assert item["minimum_system_version"] == info()["LSMinimumSystemVersion"]


def test_the_appcast_reads_sign_updates_output_only():
    with pytest.raises(ValueError):
        appcast.make("0.2.0", "error: no key in the keychain")


# ---------- the cask ----------

def test_the_cask_installs_the_release_dmg():
    cask = appcast.cask("1.2.3", "ab" * 32)
    assert 'version "1.2.3"' in cask
    assert f'sha256 "{"ab" * 32}"' in cask
    template_url = 'url "https://github.com/andrjucha7/TokenVoice/releases/download/v#{version}/TokenVoice-#{version}.dmg"'
    assert template_url in cask
    assert appcast.dmg_url("1.2.3") == template_url.split('"')[1].replace("#{version}", "1.2.3")
    assert f'url "{FEED}"' in cask  # livecheck reads the same appcast as the app
    assert 'app "TokenVoice.app"' in cask
    assert "auto_updates true" in cask  # Sparkle updates it; brew doesn't fight it


# ---------- an older build is offered the newer entry (the real Sparkle) ----------

class _Feed(http.server.SimpleHTTPRequestHandler):
    seen: list[str] = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        _Feed.seen.append(self.path)
        super().do_GET()


def serve(directory: Path):
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), lambda *a, **k: _Feed(*a, directory=str(directory), **k))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture(scope="module")
def probe(tmp_path_factory) -> Path:
    if shutil.which("swiftc") is None:
        pytest.skip("needs swiftc")
    try:
        frameworks = sparkle.ensure(sparkle.cache_dir())
    except (OSError, SystemExit) as e:
        pytest.skip(f"Sparkle {sparkle.VERSION} could not be fetched: {e}")
    return sparkle.build_probe(frameworks, tmp_path_factory.mktemp("probe"))


def old_build(tmp_path: Path, version: str, feed: str) -> Path:
    a = tmp_path / "TokenVoice.app"
    (a / "Contents" / "MacOS").mkdir(parents=True)
    (a / "Contents" / "MacOS" / "TokenVoice").write_text("")
    text = INFO.read_text().replace("__VERSION__", version)
    # Its own bundle id: Sparkle keeps its state in the host's defaults, not the real app's.
    plist = {**plistlib.loads(text.encode()), "SUFeedURL": feed,
             "CFBundleIdentifier": "io.tokenvoice.UpdateProbeTest"}
    (a / "Contents" / "Info.plist").write_bytes(plistlib.dumps(plist))
    return a


def test_an_older_build_is_offered_the_newer_appcast_entry(tmp_path, probe):
    xml, _, _ = signed_appcast(tmp_path, "0.2.0")
    (tmp_path / "appcast.xml").write_text(xml)
    server = serve(tmp_path)
    try:
        feed = f"http://127.0.0.1:{server.server_port}/appcast.xml"
        _Feed.seen.clear()
        r = subprocess.run([str(probe), str(old_build(tmp_path / "old", "0.1.0", feed))],
                           capture_output=True, text=True, timeout=60)
        assert (r.returncode, r.stdout.strip()) == (0, "offers 0.2.0"), r.stderr
        # No system profile: Sparkle would add it as a query string.
        assert _Feed.seen == ["/appcast.xml"]
        r = subprocess.run([str(probe), str(old_build(tmp_path / "same", "0.2.0", feed))],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 1, r.stdout + r.stderr
    finally:
        server.shutdown()


def test_publish_checks_the_signature_before_anything_goes_up():
    text = (ROOT / "scripts" / "publish.sh").read_text()
    assert f'REPO="{appcast.REPO.removeprefix("https://github.com/")}"' in text
    verify, upload = text.index('appcast.py" verify'), text.index("gh release create")
    assert verify < upload
    assert "set -euo pipefail" in text  # a failed check stops it


def test_publish_refuses_a_repo_that_is_not_public():
    """Sparkle and brew download without a login, so a release on a private repo reaches nobody.
    Until S30 makes it public, andrjucha7/TokenVoice is the private repo."""
    text = (ROOT / "scripts" / "publish.sh").read_text()
    check, upload = text.find("visibility"), text.index("gh release create")
    assert 0 <= check < upload
    assert "PUBLIC" in text[check:upload]

