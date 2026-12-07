"""S30: the public repo. scripts/export_public.sh writes a fresh-history copy of the tracked tree,
without the private paths, as one commit by the public GitHub identity; scripts/scan_export.py
refuses an export that holds a key, a token, a secret file or a personal email address.

The planted secrets below are put together at run time, so this file passes the scan itself."""

import importlib.util
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("scan_export", ROOT / "scripts" / "scan_export.py")
ss = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ss)
_spec = importlib.util.spec_from_file_location("export_links", ROOT / "scripts" / "export_links.py")
lk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lk)

PUBLIC = "andrjucha7 <205398352+andrjucha7@users.noreply.github.com>"
# Private, decided by the founder 2026-12-05 (Q7, then Q10).
PRIVATE_PATHS = ("docs/research", "spikes", "docs/product/pricing.md", "docs/architecture/README.md",
                 "docs/product/vision.md", "docs/product/brainstorm.md", "docs/BUILD-PLAN.md", ".hive.toml")
DOT_IO = "tokenvoice" + ".io"


def tree(tmp_path: Path, files: dict[str, str]) -> Path:
    t = tmp_path / "tree"
    for rel, text in files.items():
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        (t / rel).write_text(text)
    t.mkdir(exist_ok=True)
    return t


def rules(problems: list[str]) -> list[str]:
    """The rule names: a problem reads `<path>[:<line>]: <rule>`, never the secret itself."""
    return [p.rsplit(": ", 1)[1] for p in problems]


# ---------- the scan: contents ----------

@pytest.mark.parametrize("name,secret", [
    ("private key", "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nb3Blbn\n"),
    ("private key", "-----BEGIN " + "PRIVATE KEY-----\nMC4CAQ\n"),
    ("AWS access key", "key = AKIA" + "ABCDEFGHIJKLMNOP"),
    ("GitHub token", "token: ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"),
    ("GitHub token", "github_pat_" + "11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz"),
    ("Hugging Face token", "HF_TOKEN=hf_" + "aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789"),
    ("API key", "sk-" + "ant-api03-" + "abcdefghijklmnopqrstuvwxyz0123"),
    ("Polar token", "polar_" + "oat_" + "abcdefghijklmnopqrstuvwxyz012345"),
    ("Slack token", "xoxb-" + "1234567890-abcdefghij"),
    ("Stripe key", "sk_" + "live_" + "abcdefghijklmnop1234"),
    ("secret assignment", 'ENTITLEMENT_SIGNING_KEY = "' + "a" * 8 + "Zm9vYmFyYmF6cXV4cXV1eA==" + '"'),
])
def test_keys_and_tokens_in_a_file_are_caught(tmp_path, name, secret):
    t = tree(tmp_path, {"src/a.py": "x = 1\n" + secret + "\n"})
    problems = ss.scan(t)
    assert rules(problems) == [name]
    assert problems[0].startswith("src/a.py:2: ")
    assert secret.split()[-1] not in problems[0]  # the report never repeats the secret


@pytest.mark.parametrize("path", [
    ".env", "app/.env.local", "src/tokenvoice/_dev_keys.py", "certs/dev.pem", "a/b.p12", "AuthKey_X.p8",
    "id_ed25519", "home/.ssh/id_rsa", "tests/fixtures/entitlement/cases.json", "keys/test_ed25519.hex",
    ".claude/settings.local.json", "credentials.json", ".netrc", "x/.pypirc",
])
def test_secret_files_are_caught_by_their_path_without_reading_them(tmp_path, path):
    t = tree(tmp_path, {path: "anything\n"})
    assert ss.scan(t) == [f"{path}: secret file"]


def test_an_unknown_email_address_is_caught(tmp_path):
    t = tree(tmp_path, {"docs/a.md": "write to someone" + "@" + "example.org please\n"})
    assert ss.scan(t) == ["docs/a.md:1: email address"]


def test_public_and_third_party_email_addresses_pass(tmp_path):
    t = tree(tmp_path, {"a.md": "205398352+andrjucha7@users.noreply.github.com\n"
                                "Co-Authored-By: Claude <noreply@anthropic.com>\n"
                                "noreply@github.com\n",
                        "assets/fonts/OFL-VT323.txt": "Copyright 2011, The VT323 Project Authors (peter.hull@oikoi.com)\n",
                        "logo@2x.png.md": "see logo@2x.png and git@github.com:x/y.git\n"})
    assert ss.scan(t) == []


def test_a_personal_email_from_the_history_is_caught_even_when_allowed_elsewhere(tmp_path):
    personal = "someone.private" + "@" + "users.noreply.github.com"
    t = tree(tmp_path, {"a.md": f"by {personal.upper()}\n"})
    assert ss.scan(t, personal_emails={personal}) == ["a.md:1: personal email address"]


def test_a_file_that_was_a_secret_file_in_the_history_is_caught_under_any_name(tmp_path):
    t = tree(tmp_path, {"docs/innocent.txt": "same bytes\n"})
    blob = subprocess.run(["git", "hash-object", str(t / "docs/innocent.txt")],
                          capture_output=True, text=True, check=True).stdout.strip()
    assert ss.scan(t, secret_blobs={blob: "tests/fixtures/entitlement/test_ed25519.hex"}) == [
        "docs/innocent.txt: the content of tests/fixtures/entitlement/test_ed25519.hex"]


def test_the_history_gives_the_personal_emails_and_the_secret_blobs(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    git = lambda *a, **env: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True,
                                           env={**os.environ, **env})
    git("init", "-q")
    (repo / "tests/fixtures/entitlement").mkdir(parents=True)
    (repo / "tests/fixtures/entitlement/k.hex").write_text("00\n")
    (repo / "a.txt").write_text("a\n")
    git("add", ".")
    who = {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "me" + "@" + "mail.test",
           "GIT_COMMITTER_NAME": "b", "GIT_COMMITTER_EMAIL": "noreply@github.com"}
    git("-c", "commit.gpgsign=false", "commit", "-q", "-m", "x", **who)
    git("rm", "-q", "-r", "tests")
    git("-c", "commit.gpgsign=false", "commit", "-q", "-m", "gone", **who)
    emails, blobs = ss.from_history(repo)
    assert emails == {"me" + "@" + "mail.test"}  # noreply addresses are public
    assert list(blobs.values()) == ["tests/fixtures/entitlement/k.hex"]


# ---------- this repo ----------

def tracked_tree(tmp_path: Path) -> Path:
    t = tmp_path / "head"
    t.mkdir()
    tar = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(t)], input=tar, check=True)
    for p in PRIVATE_PATHS:
        shutil.rmtree(t / p, ignore_errors=True) if (t / p).is_dir() else (t / p).unlink(missing_ok=True)
    return t


def test_the_public_part_of_this_repo_passes_the_scan(tmp_path):
    emails, blobs = ss.from_history(ROOT)
    assert ss.scan(tracked_tree(tmp_path), personal_emails=emails, secret_blobs=blobs) == []


def test_the_project_home_files_exist_and_there_is_no_funding_file():
    for f in ("LICENSE", "README.md", "CONTRIBUTING.md", "PRIVACY.md", "docs/release.md"):
        assert (ROOT / f).is_file(), f
    lic = (ROOT / "LICENSE").read_text()
    assert lic.startswith("MIT License") and "Copyright (c) 2026 Andrej Bolliger" in lic
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True).stdout
    assert "FUNDING.yml" not in tracked and not (ROOT / ".github" / "FUNDING.yml").exists()


def test_the_readme_says_how_to_install_build_and_what_is_sent():
    readme = (ROOT / "README.md").read_text()
    for must in ("brew install --cask andrjucha7/tap/tokenvoice", "github.com/andrjucha7/TokenVoice/releases",
                 "scripts/build_app.sh", "PRIVACY.md", "CC BY 4.0", "Kyutai", "VCTK", "Alba MacKenna", "LICENSE"):
        assert must in readme, must


def test_privacy_names_the_only_two_hosts_and_nothing_collected():
    privacy = (ROOT / "PRIVACY.md").read_text()
    for must in ("huggingface.co", "github.com", "sha256", "system profile", "telemetry", "crash report", "account"):
        assert must in privacy.lower() or must in privacy, must


def test_the_retired_domain_is_gone_from_the_repo():
    found = subprocess.run(["git", "-C", str(ROOT), "grep", "-n", "-F", DOT_IO], capture_output=True, text=True).stdout
    assert found == ""


# ---------- the export ----------

def export(src: Path, dest: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(src / "scripts" / "export_public.sh"), str(dest)], capture_output=True, text=True,
                          env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"})


def git_out(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def test_the_export_is_one_commit_by_the_public_identity_without_the_private_paths(tmp_path):
    dest = tmp_path / "public"
    r = export(ROOT, dest)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git_out(dest, "rev-list", "--count", "HEAD") == "1"
    assert git_out(dest, "log", "-1", "--format=%an <%ae>") == PUBLIC
    assert git_out(dest, "log", "-1", "--format=%cn <%ce>") == PUBLIC
    assert git_out(dest, "remote") == ""  # nothing to push to: the founder adds the remote
    assert git_out(dest, "status", "--porcelain") == ""
    files = set(git_out(dest, "ls-files").splitlines())
    head = set(git_out(ROOT, "ls-files").splitlines())
    private = {f for f in head if any(f == p or f.startswith(p + "/") for p in PRIVATE_PATHS)}
    # In the public repo itself `private` is empty; the planted test below covers the leaving out there.
    assert not files & private
    assert files == head - private
    assert git_out(dest, "show", "HEAD:LICENSE") == git_out(ROOT, "show", "HEAD:LICENSE")
    # Q10: no public file points at a file that stayed private, and the script says how many it changed.
    assert lk.dangling(dest, sorted(private), PRIVATE_PATHS) == []
    assert re.search(r"rewrote \d+ references to files that are not public", r.stdout)


def planted_repo(tmp_path: Path, secret_path: str, text: str) -> Path:
    src = tmp_path / "src"
    (src / "scripts").mkdir(parents=True)
    for f in ("export_public.sh", "export_links.py", "scan_export.py", "scan_rules.py"):
        shutil.copy2(ROOT / "scripts" / f, src / "scripts" / f)
    (src / "README.md").write_text("hello\n")
    (src / secret_path).parent.mkdir(parents=True, exist_ok=True)
    (src / secret_path).write_text(text)
    g = lambda *a: subprocess.run(["git", "-C", str(src), *a], check=True, capture_output=True)
    g("init", "-q")
    g("add", ".")
    g("-c", "user.name=t", "-c", "user.email=noreply@github.com", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "x")
    return src


def test_the_export_refuses_a_tree_that_fails_the_scan_and_writes_nothing(tmp_path):
    src = planted_repo(tmp_path, "src/k.txt", "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIE\n")
    dest = tmp_path / "public"
    r = export(src, dest)
    assert r.returncode != 0
    assert "src/k.txt:1: private key" in r.stdout + r.stderr
    assert not dest.exists()


def test_the_export_leaves_out_the_private_paths_before_the_scan(tmp_path):
    """A key in docs/research never goes public, so it does not stop the export either."""
    src = planted_repo(tmp_path, "docs/research/notes.md", "AKIA" + "ABCDEFGHIJKLMNOP\n")
    dest = tmp_path / "public"
    r = export(src, dest)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git_out(dest, "ls-files").splitlines() == ["README.md", "scripts/export_links.py", "scripts/export_public.sh",
                                                    "scripts/scan_export.py",
                                                    "scripts/scan_rules.py"]


def test_the_export_refuses_a_folder_that_is_not_empty(tmp_path):
    dest = tmp_path / "public"
    dest.mkdir()
    (dest / "keep.txt").write_text("mine\n")
    r = export(ROOT, dest)
    assert r.returncode != 0 and "not empty" in r.stderr
    assert [p.name for p in dest.iterdir()] == ["keep.txt"]


def test_the_export_never_pushes():
    script = (ROOT / "scripts" / "export_public.sh").read_text()
    code = "\n".join(l for l in script.splitlines() if not l.lstrip().startswith("#"))
    assert "push" not in code and "remote add" not in code and "gh " not in code


# ---------- a plain swift build (from the S14 review) ----------

@pytest.mark.skipif(shutil.which("swift") is None, reason="needs swift")
def test_a_plain_swift_build_compiles():
    """A clone builds with a plain `swift build` in app/: Sparkle is optional there (no updater),
    and scripts/build_app.sh stays the supported build that links it."""
    r = subprocess.run(["swift", "build", "--product", "TokenVoice"], cwd=ROOT / "app", capture_output=True, text=True)
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]


# ---------- references to files that stay private (Q10) ----------

def test_the_private_paths_are_removed_and_references_to_them_become_plain_text(tmp_path):
    t = tree(tmp_path, {
        "docs/research/polar.md": "notes\n",
        "docs/product/vision.md": "vision\n",
        "docs/product/mvp.md": "See `../research/polar.md` and [the vision](vision.md#business).\n"
                               "Harvested from `vision.md` § Business shape and `scope.md`.\n",
        "docs/scope.md": "scope\n",
        "docs/spikes/s6.md": "Run `spikes/s6_probe.py`; see `../scope.md` and [S6](s6.md).\n",
        "spikes/s6_probe.py": "print(1)\n",
        "README.md": "[Privacy](PRIVACY.md) and https://example.org/spikes/x\n",
        "PRIVACY.md": "p\n",
    })
    changed = lk.export_tree(t, ["docs/research", "spikes", "docs/product/vision.md"])
    assert changed == 4
    assert not (t / "docs/research").exists() and not (t / "spikes").exists()
    assert not (t / "docs/product/vision.md").exists()
    assert (t / "docs/product/mvp.md").read_text() == (
        "See the research notes (not public) and the vision.\n"
        "Harvested from the product vision (not public) § Business shape and `scope.md`.\n")
    assert (t / "docs/spikes/s6.md").read_text() == "Run the spike code (not public); see `../scope.md` and [S6](s6.md).\n"
    assert (t / "README.md").read_text() == "[Privacy](PRIVACY.md) and https://example.org/spikes/x\n"


def test_a_link_to_a_missing_file_or_a_private_one_is_dangling(tmp_path):
    t = tree(tmp_path, {"a.md": "[gone](docs/gone.md), [ok](b.md), [web](https://x.org/y.md), [top](#top)\n"
                                "`docs/BUILD-PLAN.md` and `b.md`\n",
                        "b.md": "b\n"})
    assert lk.dangling(t, ["docs/BUILD-PLAN.md"]) == ["a.md:1: docs/gone.md", "a.md:2: docs/BUILD-PLAN.md"]


def test_a_bare_file_name_matches_only_a_private_file_named_in_the_list(tmp_path):
    """`settings.json` names tokenvoiced's file, not the copy inside the private spike folder."""
    t = tree(tmp_path, {"spikes/p/.claude/settings.json": "{}\n", "docs/product/pricing.md": "old\n",
                        "docs/code-design.md": "Only tokenvoiced writes `settings.json`; see `pricing.md`.\n"})
    assert lk.export_tree(t, ["spikes", "docs/product/pricing.md"]) == 1
    assert (t / "docs/code-design.md").read_text() == (
        "Only tokenvoiced writes `settings.json`; see the retired pricing page (not public).\n")


def test_the_public_docs_hold_no_founder_name_country_payment_provider_or_lawyer(tmp_path):
    """Q11 (founder, 2026-12-05): the public Markdown keeps the design, not the founder's first name,
    the country, the retired payment provider or the legal review. LICENSE names the copyright holder."""
    words = re.compile(r"(?i)\b(andrej|switzerland|swiss|polar|lawyer)\b")
    t = tracked_tree(tmp_path)
    found = [f"{p.relative_to(t)}:{n}: {m.group(0)}" for p in sorted(t.rglob("*.md"))
             if p.relative_to(t).as_posix() != "docs/release.md"  # lists the scan's Polar-token rule
             for n, line in enumerate(p.read_text().splitlines(), 1) for m in words.finditer(line)]
    assert found == []
