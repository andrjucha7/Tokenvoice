"""S13: the release check fails a bundle that needs anything outside itself, carries dev or test files,
has a broken signature, or is signed with entitlements nobody reviewed. Each case is planted."""

import importlib.util
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("release_check", ROOT / "scripts" / "release_check.py")
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)

needs_clang = pytest.mark.skipif(shutil.which("clang") is None, reason="needs clang")


def app(tmp_path: Path) -> Path:
    a = tmp_path / "T.app"
    (a / "Contents" / "MacOS").mkdir(parents=True)
    (a / "Contents" / "Resources" / "python" / "tokenvoice").mkdir(parents=True)
    (a / "Contents" / "Resources" / "python" / "tokenvoice" / "__init__.py").write_text("")
    return a


def cc(src: str, out: Path, *args: str) -> Path:
    c = out.with_suffix(".c")
    c.write_text(src)
    subprocess.run(["clang", str(c), "-o", str(out), *args], check=True, capture_output=True)
    c.unlink()
    return out


@needs_clang
def test_a_library_outside_the_bundle_is_caught(tmp_path):
    outside = cc("int f(void){return 1;}", tmp_path / "libout.dylib", "-dynamiclib",
                 "-install_name", str(tmp_path / "libout.dylib"))
    a = app(tmp_path)
    exe = a / "Contents" / "MacOS" / "T"
    cc("int f(void); int main(void){return f();}", exe, str(outside))
    assert rc.foreign_links(a) == [(str(exe.relative_to(a)), str(outside))]


@needs_clang
def test_system_libraries_and_loader_relative_ones_pass(tmp_path):
    a = app(tmp_path)
    lib = cc("int f(void){return 1;}", a / "Contents" / "MacOS" / "libin.dylib", "-dynamiclib",
             "-install_name", "@loader_path/libin.dylib")
    cc("int f(void); int main(void){return f();}", a / "Contents" / "MacOS" / "T", str(lib))
    assert rc.foreign_links(a) == []


@needs_clang
def test_an_rpath_outside_the_bundle_is_caught(tmp_path):
    a = app(tmp_path)
    cc("int main(void){return 0;}", a / "Contents" / "MacOS" / "T", "-Wl,-rpath,/opt/homebrew/lib")
    assert rc.foreign_links(a) == [("Contents/MacOS/T", "rpath /opt/homebrew/lib")]


@needs_clang
def test_an_rpath_into_the_system_passes(tmp_path):
    a = app(tmp_path)
    cc("int main(void){return 0;}", a / "Contents" / "MacOS" / "T", "-Wl,-rpath,/usr/lib/swift")
    assert rc.foreign_links(a) == []


@needs_clang
def test_build_machine_rpaths_are_dropped(tmp_path):
    # Wheels and the Swift toolchain leave rpaths into the machine that built them.
    a = app(tmp_path)
    exe = cc("int main(void){return 0;}", a / "Contents" / "MacOS" / "T",
             "-Wl,-rpath,/opt/homebrew/lib", "-Wl,-rpath,@loader_path", "-Wl,-rpath,/usr/lib/swift")
    assert rc.drop_foreign_rpaths(a) == [("Contents/MacOS/T", "/opt/homebrew/lib")]
    assert rc.foreign_links(a) == []
    assert [t for c, t in rc._load_commands(exe) if c == "LC_RPATH"] == ["@loader_path", "/usr/lib/swift"]


def test_sys_path_outside_the_bundle_is_caught(tmp_path):
    # This test's own Python lives outside the planted bundle, so its stdlib is outside.
    a = app(tmp_path)
    escapes = rc.sys_path_escapes(Path(sys.executable), a)
    assert escapes and all(not p.startswith(str(a)) for p in escapes)


def test_sys_path_inside_the_bundle_passes():
    a = Path("/Applications/T.app")
    assert rc.outside(["/Applications/T.app/Contents/Resources/python",
                       "/Applications/T.app/Contents/Resources/runtime/lib/python312.zip"], a) == []
    assert rc.outside(["/Applications/T.app-evil/x", ""], a) == ["/Applications/T.app-evil/x", ""]


def test_a_leftover_dev_key_file_is_caught(tmp_path):
    """S32 removed the license code, but an old checkout may still hold the dev key file that
    `build_app.sh` would copy in: the release must refuse it."""
    a = app(tmp_path)
    py = a / "Contents" / "Resources" / "python" / "tokenvoice"
    (py / "_dev_keys.py").write_text("KEYS = []")
    assert rc.forbidden_files(a) == ["Contents/Resources/python/tokenvoice/_dev_keys.py"]


def test_test_folders_are_caught(tmp_path):
    a = app(tmp_path)
    site = a / "Contents" / "Resources" / "runtime" / "lib" / "python3.12" / "site-packages" / "numpy" / "tests"
    site.mkdir(parents=True)
    (site / "test_x.py").write_text("")
    assert rc.forbidden_files(a) == [
        "Contents/Resources/runtime/lib/python3.12/site-packages/numpy/tests",
    ]


def test_stray_tests_in_our_code_are_caught_but_not_in_third_party_packages(tmp_path):
    # torch imports its own test_case.py, and numpy ships a conftest.py: those stay.
    a = app(tmp_path)
    py = a / "Contents" / "Resources" / "python"
    (py / "conftest.py").write_text("")
    (py / "tokenvoice" / "test_cli.py").write_text("")
    site = a / "Contents" / "Resources" / "runtime" / "lib" / "python3.12" / "site-packages"
    (site / "torch" / "_dynamo").mkdir(parents=True)
    (site / "torch" / "_dynamo" / "test_case.py").write_text("")
    (site / "numpy").mkdir()
    (site / "numpy" / "conftest.py").write_text("")
    assert rc.forbidden_files(a) == ["Contents/Resources/python/conftest.py",
                                     "Contents/Resources/python/tokenvoice/test_cli.py"]


def test_a_clean_bundle_has_no_forbidden_files(tmp_path):
    assert rc.forbidden_files(app(tmp_path)) == []


@needs_clang
def test_a_file_added_after_signing_is_caught(tmp_path):
    a = app(tmp_path)
    cc("int main(void){return 0;}", a / "Contents" / "MacOS" / "T", )
    (a / "Contents" / "Info.plist").write_bytes(plistlib.dumps(
        {"CFBundleIdentifier": "io.example.t", "CFBundleExecutable": "T", "CFBundlePackageType": "APPL"}))
    subprocess.run(["codesign", "--force", "--sign", "-", str(a)], check=True, capture_output=True)
    assert rc.signature_problems(a) == ""
    cache = a / "Contents" / "Resources" / "python" / "tokenvoice" / "__pycache__"
    cache.mkdir()
    (cache / "__init__.cpython-312.pyc").write_bytes(b"x")
    assert rc.signature_problems(a) != ""


@needs_clang
def test_entitlements_nobody_reviewed_are_caught(tmp_path):
    exe = cc("int main(void){return 0;}", tmp_path / "T")
    reviewed = {"com.apple.security.automation.apple-events": True}
    signed = {**reviewed, "com.apple.security.cs.disable-library-validation": True}
    ent = tmp_path / "e.plist"
    ent.write_bytes(plistlib.dumps(signed))
    subprocess.run(["codesign", "--force", "--sign", "-", "--entitlements", str(ent), str(exe)],
                   check=True, capture_output=True)
    assert rc.signed_entitlements(exe) == signed
    assert rc.entitlement_mismatches(signed, reviewed) == ["+ com.apple.security.cs.disable-library-validation"]
    assert rc.entitlement_mismatches(reviewed, signed) == ["- com.apple.security.cs.disable-library-validation"]
    assert rc.entitlement_mismatches(reviewed, reviewed) == []


def stub_python(a: Path, script: str) -> Path:
    """Plants runtime/bin/python3.12 as a shell script, and python3 linking to it as in the real
    runtime, standing in for the bundled Python."""
    bin_ = a / "Contents" / "Resources" / "runtime" / "bin"
    bin_.mkdir(parents=True, exist_ok=True)
    py = bin_ / "python3.12"
    py.write_text("#!/bin/sh\n" + script)
    py.chmod(0o755)
    (bin_ / "python3").symlink_to("python3.12")
    return py


def ship_launcher(a: Path) -> Path:
    launcher = a / "Contents" / "Resources" / "runtime" / "bin" / "tokenvoice"
    shutil.copy2(ROOT / "packaging" / "tokenvoice", launcher)
    return launcher


def test_the_launcher_runs_the_bundled_python_through_a_symlink(tmp_path):
    # ~/.local/bin/tokenvoice links to it: it must find the bundle from the link's target.
    a = app(tmp_path)
    stub_python(a, 'echo "$0|$PYTHONPATH|$PYTHONNOUSERSITE$PYTHONSAFEPATH$PYTHONDONTWRITEBYTECODE|${PYTHONHOME-unset}|$*"\n')
    link = tmp_path / "bin" / "tokenvoice"
    link.parent.mkdir()
    link.symlink_to(ship_launcher(a))
    out = subprocess.run([str(link), "run", "claude"], env={"PATH": "/usr/bin:/bin", "PYTHONHOME": "/x"},
                         capture_output=True, text=True, check=True).stdout
    # The same Python path Supervisor starts tokenvoiced with (rc.PYTHON), so the CLI and the app
    # run the same binary.
    assert out == f"{a / rc.PYTHON}|{a}/Contents/Resources/python|111|unset|-m tokenvoice.cli run claude\n"


def test_a_missing_or_failing_launcher_is_caught(tmp_path):
    a = app(tmp_path)
    stub_python(a, "exit 3\n")
    assert rc.launcher_problems(a) == ["no tokenvoice launcher at Contents/Resources/runtime/bin/tokenvoice"]
    launcher = ship_launcher(a)
    assert rc.launcher_problems(a) == ["the tokenvoice launcher fails: `tokenvoice --help` exits 3"]
    launcher.chmod(0o644)
    assert rc.launcher_problems(a) == ["the tokenvoice launcher is not executable"]


def test_a_working_launcher_passes(tmp_path):
    a = app(tmp_path)
    stub_python(a, "exit 0\n")
    ship_launcher(a)
    assert rc.launcher_problems(a) == []


def ship_build(a: Path, text: str | None) -> None:
    """Plants tokenvoice/build.py (None: leaves it out) and a python3 that runs this test's Python."""
    if text is not None:
        (a / "Contents" / "Resources" / "python" / "tokenvoice" / "build.py").write_text(text)
    stub_python(a, f'exec "{sys.executable}" "$@"\n')


def test_a_release_with_remote_capture_on_is_caught(tmp_path):
    # S19: the dev build's switch, as the repo has it.
    a = app(tmp_path)
    ship_build(a, (ROOT / "src" / "tokenvoice" / "build.py").read_text())
    assert rc.build_problems(a) == ["remote capture is on: tokenvoice/build.py has REMOTE_HOSTS = True"]


def test_a_release_without_the_switch_is_caught(tmp_path):
    a = app(tmp_path)
    ship_build(a, None)
    [problem] = rc.build_problems(a)
    assert problem.startswith("tokenvoice.build does not load: ") and "build" in problem


def test_the_release_build_turns_remote_capture_off(tmp_path):
    # release.sh runs `release_check.py --release-build` on the bundle build_app.sh assembled.
    a = app(tmp_path)
    ship_build(a, (ROOT / "src" / "tokenvoice" / "build.py").read_text())
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "release_check.py"), "--release-build", str(a)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert rc.build_problems(a) == []


def test_the_release_command_has_no_ssh_or_remote(tmp_path):
    # End to end: the sources as build_app.sh copies them, release.sh's --release-build, the launcher.
    a = app(tmp_path)
    py = a / "Contents" / "Resources" / "python" / "tokenvoice"
    shutil.rmtree(py)
    shutil.copytree(ROOT / "src" / "tokenvoice", py, ignore=shutil.ignore_patterns("__pycache__", "_dev_keys.py"))
    stub_python(a, f'exec "{sys.executable}" "$@"\n')
    launcher = ship_launcher(a)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "TOKENVOICE_HOME": str(tmp_path / "data")}
    tokenvoice = lambda *args: subprocess.run([str(launcher), *args], env=env, capture_output=True, text=True)
    dev = tokenvoice("remote", "list")
    assert (dev.returncode, dev.stdout) == (0, "no remote hosts registered\n"), dev.stderr
    subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "release_check.py"), "--release-build", str(a)],
                   check=True)
    for argv in (["remote", "list"], ["ssh", "-V"]):  # -V: a dev build's ssh only prints its version
        r = tokenvoice(*argv)
        assert r.returncode == 2 and f"invalid choice: '{argv[0]}'" in r.stderr, (argv, r.stderr)


@needs_clang
def test_a_loader_relative_link_that_climbs_out_of_the_bundle_is_caught(tmp_path):
    a = app(tmp_path)
    escape = "@loader_path/../../../../usr/local/lib/libx.dylib"
    lib = cc("int f(void){return 1;}", tmp_path / "libx.dylib", "-dynamiclib", "-install_name", escape)
    cc("int f(void); int main(void){return f();}", a / "Contents" / "MacOS" / "T", str(lib),
       "-Wl,-rpath,@loader_path/../../..")
    assert rc.foreign_links(a) == [("Contents/MacOS/T", escape), ("Contents/MacOS/T", "rpath @loader_path/../../..")]


@needs_clang
def test_an_unsigned_executable_is_reported_not_raised(tmp_path):
    exe = cc("int main(void){return 0;}", tmp_path / "T")
    subprocess.run(["codesign", "--remove-signature", str(exe)], check=True, capture_output=True)
    assert rc.signed_entitlements(exe) is None


@pytest.mark.skipif(not Path("/usr/bin/python3").exists(), reason="needs the system Python")
def test_the_check_runs_on_the_system_python_release_sh_uses(tmp_path):
    # release.sh runs `python3 -I scripts/release_check.py`; on a build Mac that is /usr/bin/python3 (3.9).
    r = subprocess.run(["/usr/bin/python3", "-I", str(ROOT / "scripts" / "release_check.py"), "--macho", str(app(tmp_path))],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_the_check_runs_python_with_the_environment_supervisor_gives_tokenvoiced(tmp_path):
    # The three copies (Supervisor.swift, packaging/tokenvoice, daemon_env) cannot share one source.
    swift = (ROOT / "app" / "Sources" / "TokenVoice" / "Supervisor.swift").read_text()
    set_by_app = set(re.findall(r'env\["(PYTHON\w+)"\] = "1"', swift))
    assert set_by_app == {"PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE", "PYTHONSAFEPATH"}
    assert 'env["PYTHONHOME"] = nil' in swift
    env = rc.daemon_env(app(tmp_path))
    # daemon_env starts from nothing, so it has no PYTHONHOME to unset.
    assert {k for k in env if k.startswith("PYTHON")} == set_by_app | {"PYTHONPATH"}
    launcher = (ROOT / "packaging" / "tokenvoice").read_text()
    assert all(f"{k}=1" in launcher for k in set_by_app) and "unset PYTHONHOME" in launcher


NOTARIZED = """/x/TokenVoice.dmg: accepted
source=Notarized Developer ID
origin=Developer ID Application: Someone (ABCDE12345)
"""


def test_gatekeeper_accepts_only_a_notarized_developer_id():
    assert rc.gatekeeper_problems(NOTARIZED) == []
    unnotarized = NOTARIZED.replace("source=Notarized Developer ID", "source=Developer ID")
    assert rc.gatekeeper_problems(unnotarized) == ["Gatekeeper's source is not Notarized Developer ID: Developer ID"]
    assert rc.gatekeeper_problems("/x/TokenVoice.dmg: rejected\n") == [
        "Gatekeeper's source is not Notarized Developer ID: none"]


def test_the_gatekeeper_mode_reads_spctl_from_stdin(tmp_path):
    run = lambda text: subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "release_check.py"), "--gatekeeper"],
                                      input=text, capture_output=True, text=True)
    assert run(NOTARIZED).returncode == 0
    bad = run("source=Developer ID\n")
    assert bad.returncode == 1 and "not Notarized Developer ID" in bad.stdout


@needs_clang
def test_an_app_that_does_not_link_sparkle_is_caught(tmp_path):
    """S30: a plain `swift build` compiles without Sparkle; the release must still have it."""
    a = app(tmp_path)
    cc("int main(void){return 0;}", a / "Contents" / "MacOS" / "TokenVoice")
    assert rc.sparkle_link_problems(a) == ["Contents/MacOS/TokenVoice does not link Sparkle.framework"]


@needs_clang
def test_an_app_that_links_sparkle_passes(tmp_path):
    a = app(tmp_path)
    fw = a / "Contents" / "Frameworks" / "Sparkle.framework" / "Versions" / "B"
    fw.mkdir(parents=True)
    lib = cc("int f(void){return 1;}", fw / "Sparkle", "-dynamiclib",
             "-install_name", "@rpath/Sparkle.framework/Versions/B/Sparkle")
    cc("int f(void); int main(void){return f();}", a / "Contents" / "MacOS" / "TokenVoice", str(lib),
       "-Wl,-rpath,@executable_path/../Frameworks")
    assert rc.sparkle_link_problems(a) == []


def test_an_app_without_its_binary_is_reported_not_raised(tmp_path):
    assert rc.sparkle_link_problems(app(tmp_path)) == ["no Contents/MacOS/TokenVoice"]
