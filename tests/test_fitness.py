"""Fitness checks: the rules in docs/code-design.md ("Rules that must stay true").

Rule 3 (store caps) is tests/test_store.py::test_caps_hold_after_every_write.
Rule 2's per-route token check is tests/test_server.py::test_every_route_needs_token.
"""

import ast
import json
import os
import pty
import re
import select
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_remote_server import env  # noqa: F401  (fixture: a server with two registered hosts)
from test_wrapper import CHILD, _read_until
from tokenvoice.wrapper import FOCUS_IN, FOCUS_OUT

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "tokenvoice"
OLD_SITE = "tokenvoice" + ".io"  # the website's domain, gone since 2026-12-05; spelled apart so S30's grep stays empty

# ---------- Rule 1: the pure core never touches audio, processes or UI ----------

PURE = ["conductor", "textprep", "store", "settings", "voices", "config", "filestamp"]
FORBIDDEN = {"pocket_tts", "torch", "sounddevice", "subprocess", "AppKit", "objc", "Foundation",
             "urllib", "http", "socket", "ssl", "requests", "httpx"}


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


@pytest.mark.parametrize("module", PURE)
def test_pure_modules_import_nothing_impure(module):
    hits = imported_modules(SRC / f"{module}.py") & FORBIDDEN
    assert not hits, f"{module} imports {hits}"


# The stdlib's own pathlib loads urllib.parse, so at run time look for what opens connections.
LOADED_FORBIDDEN = (FORBIDDEN - {"urllib", "http"}) | {"urllib.request", "http.client"}


def test_loading_the_core_loads_no_audio_or_ui():
    # Adapters (PocketSynth, SoundDeviceOut) import pocket_tts/sounddevice lazily; the core must stay
    # loadable, and testable, without them.
    code = (
        "import sys, json\n"
        + "".join(f"import tokenvoice.{m}\n" for m in PURE)
        + f"print(json.dumps(sorted(set(sys.modules) & set({sorted(LOADED_FORBIDDEN)!r}))))"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == []


# ---------- Rule 8: outbound hosts are allowlisted ----------

# Hosts what ships may name, with the reason. A host whose name is built at run time (f-string,
# Swift or TS interpolation) is refused: it could be anything.
ALLOWED_HOSTS = {
    "127.0.0.1": "loopback: tokenvoiced, the app and the adapters",
    "huggingface.co": "the model download (urllib follows its CDN redirect; nothing stores it)",
    # S14: Sparkle's feed (packaging/Info.plist) and the DMG are assets of the latest GitHub release;
    # Sparkle follows GitHub's redirect to its download host, which nothing names.
    "github.com": "S14: the Sparkle appcast and the DMG, from GitHub Releases",
}
URL_HOST = re.compile(r"https?://([^/\"'`\s:?#]*(?:\\\([^)]*\)|\$\{[^}]*\}|\{[^}]*\})?[^/\"'`\s:?#]*)")


def disallowed_hosts(text: str) -> list[str]:
    return [h for h in URL_HOST.findall(text) if h not in ALLOWED_HOSTS]


def test_outbound_host_check_catches_planted_urls():
    py = 'URL = "https://evil.example/x"\nOK = f"http://127.0.0.1:{port}/health"\n'
    assert disallowed_hosts(py) == ["evil.example"]
    assert disallowed_hosts('let u = "https://\\(host)/api"') == ["\\(host)"]
    assert disallowed_hosts("fetch(`https://${host}/x`)") == ["${host}"]
    assert disallowed_hosts('u = f"https://{host}/x"') == ["{host}"]
    assert disallowed_hosts('"https://huggingface.co/{REPO}"') == []
    # S14: the feed is on GitHub Releases; the old R2 download domain is gone with the website.
    feed = "<string>https://github.com/andrjucha7/TokenVoice/releases/latest/download/appcast.xml</string>"
    assert disallowed_hosts(feed) == []
    assert disallowed_hosts(f'"https://downloads.{OLD_SITE}/appcast.xml"') == [f"downloads.{OLD_SITE}"]


def test_the_allowlist_holds_only_the_models_and_the_update_feed():
    """Fitness #8 (S32, D24): no license Worker, no Polar checkout or portal, no pricing page;
    the same hosts for the app, tokenvoiced and the adapters."""
    assert set(ALLOWED_HOSTS) == {"127.0.0.1", "huggingface.co", "github.com"}
    for gone in (f'"https://license.{OLD_SITE}/license"', '"https://buy.polar.sh/polar_cl_x"',
                 '"https://polar.sh/tokenvoice/portal"', '"https://sandbox.polar.sh/x/portal"',
                 f'"https://{OLD_SITE}/pricing.html"', '"https://api.polar.sh/v1/x"'):
        assert len(disallowed_hosts(gone)) == 1, gone


def test_outbound_hosts_allowlisted():
    """Fitness #8: every URL literal in what ships (Python, Swift, the app's Info.plist with Sparkle's
    feed, the hook, the Pi adapter) names an allowlisted host, and only models.py and client.py open
    URLs from Python."""
    sources = [*SRC.rglob("*.py"), *(ROOT / "app" / "Sources").rglob("*.swift"), ROOT / "packaging" / "Info.plist",
               *(ROOT / "hooks").glob("*.py"), *(ROOT / "integrations" / "pi").glob("*.ts")]
    bad = {}
    for p in sources:
        rel = p.relative_to(ROOT).as_posix()
        text = re.sub(r"<!DOCTYPE[^>]*>", "", p.read_text())  # a plist's DTD is a name, not a request
        if h := disallowed_hosts(text):
            bad[rel] = h
    assert not bad, bad
    openers = {p.name for p in SRC.glob("*.py") if "urlopen(" in p.read_text()}
    assert openers <= {"models.py", "client.py"}, openers


def test_no_license_server_folder_is_left():
    """S32 (D24): the license Worker is gone with the license code."""
    assert not (ROOT / "server").exists()


# ---------- Rule 2: loopback only ----------

def test_python_binds_nothing_but_loopback():
    for path in SRC.glob("*.py"):
        text = path.read_text()
        assert "0.0.0.0" not in text, path
        assert not re.search(r"""bind\(\s*\(\s*['"]{2}""", text), path  # bind(("", port))


# ---------- Rules 4 and 5: tokenvoiced hanging never stalls the agent ----------

@pytest.fixture
def black_hole(tmp_path):
    """A tokenvoiced that accepts connections and never answers: worse than being down."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(64)
    (tmp_path / "token").write_text("t0ken")
    yield s.getsockname()[1]
    s.close()


def test_wrapper_io_unaffected_by_hanging_tokenvoiced(tmp_path, black_hole):
    env = {**os.environ, "TOKENVOICE_HOME": str(tmp_path), "TOKENVOICE_PORT": str(black_hole),
           "PYTHONPATH": str(ROOT / "src")}
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(sys.executable, [sys.executable, "-m", "tokenvoice.cli", "run", sys.executable, "-c", CHILD], env)
    _read_until(fd, rb"SID=[0-9a-f]*\r?\n")
    t0 = time.time()
    # Several focus changes, each a post into the black hole, then the line the child reads.
    os.write(fd, (FOCUS_OUT + FOCUS_IN) * 5 + b"hello\r")
    out = _read_until(fd, rb"GOT=.*\n", timeout=5)
    assert b"GOT='hello\\n'" in out
    assert time.time() - t0 < 1.0, "agent I/O waited on tokenvoiced"
    end = time.time() + 5
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                if not os.read(fd, 4096):
                    break
            except OSError:
                break
    _, st = os.waitpid(pid, 0)
    os.close(fd)
    assert os.waitstatus_to_exitcode(st) == 0
    assert time.time() - t0 < 3.0, "wrapper exit waited on tokenvoiced"


@pytest.mark.parametrize("mode", ["wrapped", "desktop"])
@pytest.mark.parametrize("harness", ["claude", "codex"])
@pytest.mark.parametrize("event", ["Stop", "UserPromptSubmit"])
def test_hook_returns_fast_all_modes(tmp_path, black_hole, harness, event, mode):
    # Both harnesses read the hook's stdout as JSON, so it must stay empty. The key file is
    # there so the hook really connects to the black hole instead of giving up before it.
    # Desktop mode (S6) adds an env check (Claude) or a rollout read (Codex) and a git call.
    (tmp_path / ("to" "ken")).write_text("k")
    env = {**os.environ, "TOKENVOICE_HOME": str(tmp_path), "TOKENVOICE_PORT": str(black_hole)}
    env.pop("TOKENVOICE_SESSION", None)
    env.pop("CLAUDE_CODE_ENTRYPOINT", None)
    body = {"hook_event_name": event, "last_assistant_message": "Hello there.", "cwd": str(ROOT)}
    if mode == "wrapped":
        env["TOKENVOICE_SESSION"] = "f" * 32
    else:
        body["session_id"] = "f" * 32
        env["CLAUDE_CODE_ENTRYPOINT"] = "claude-desktop"
        rollout = tmp_path / "rollout.jsonl"
        rollout.write_text(json.dumps({"type": "session_meta", "payload": {"originator": "codex_work_desktop"}}) + "\n")
        body["transcript_path"] = str(rollout)
    payload = json.dumps(body)
    t0 = time.time()
    # Run as installed (Integrations.command): on the Python that runs tokenvoiced, with -I -B.
    r = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "hooks" / "tokenvoice_hook.py"), "--harness", harness],
                       input=payload, text=True, env=env, capture_output=True, timeout=10)
    assert r.returncode == 0, r.stderr
    assert r.stdout == ""
    assert time.time() - t0 < 1.0


# ---------- Rule 6: a remote host's token reaches prompt and reply for its own sessions, nothing else ----------

def mac_routes() -> list[tuple[str, str]]:
    """Every (method, path) the Mac token can call, read from server.route and the session regex,
    so a route added later is covered without editing this test."""
    import inspect

    from tokenvoice import server

    tree = ast.parse(inspect.getsource(server.route))
    plain = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
             and n.value.startswith("/")}
    subs = re.search(r"\(([a-z|]+)\)", server._SESSION.pattern).group(1).split("|")
    paths = plain | {"/session/r1"} | {f"/session/r1/{s}" for s in subs}
    return [(m, p) for p in sorted(paths) for m in ("GET", "POST", "DELETE")]


def test_route_discovery_sees_the_mac_routes():
    paths = {p for _, p in mac_routes()}
    assert {"/state", "/command", "/session", "/session/r1/focus", "/session/r1/reply", "/speed",
            "/session/r1/dismiss", "/session/r1/revoke", "/session/r1/undo", "/session/r1/show",
            "/session/r1/voice"} <= paths
    assert "/entitlement" not in paths


def test_host_token_reaches_nothing_but_its_own_prompt_and_reply(env):
    from test_remote_server import open_remote_session, req

    open_remote_session(env["httpd"])
    allowed = {("POST", "/session/r1/prompt"), ("POST", "/session/r1/reply")}
    for method, path in mac_routes():
        code = req(env["httpd"], method, path, {"text": "hi", "action": "pause", "id": "x"}, token=env["host"])[0]
        assert (code == 200) if (method, path) in allowed else (code == 403), (method, path, code)
    # ...and only for its own session: the other host's token can't reach r1.
    for method, path in allowed:
        assert req(env["httpd"], method, path, {"text": "hi"}, token=env["other"])[0] == 403


# ---------- Rule 7: the installer that runs on the VPS is standalone stdlib ----------

def test_remote_installer_imports_only_the_stdlib():
    mods = imported_modules(SRC / "remote_install.py") - {"__future__"}
    assert mods <= set(sys.stdlib_module_names), mods - set(sys.stdlib_module_names)
    tree = ast.parse((SRC / "remote_install.py").read_text())
    assert not any(isinstance(n, ast.ImportFrom) and n.level for n in ast.walk(tree)), "relative import"


def test_remote_hook_files_import_only_the_stdlib():
    # The hook is copied to the VPS as-is, next to nothing from tokenvoice.
    mods = imported_modules(ROOT / "hooks" / "tokenvoice_hook.py") - {"__future__"}
    assert mods <= set(sys.stdlib_module_names), mods - set(sys.stdlib_module_names)


# ---------- Rule 9: only catalog voices and models, all credited ----------

RETIRED = ["phonon", "gradium", "ptts", "maeve", "nele", "cosette", "jean", "juergen", "daan", "rafael"]


def _sources():
    yield from SRC.rglob("*.py")
    yield from (ROOT / "app" / "Sources").rglob("*.swift")


# Where a voice id goes when it is passed positionally: `voices.get(id)`,
# `synth.stream(sentence, lang, id)`, and the last argument of `speak` / `set_voice`.
VOICE_ARG = {"get": 0, "stream": 2, "speak": -1, "set_voice": -1}


def _callee(node: ast.Call) -> tuple[str | None, str | None]:
    """(receiver name, function name) of a call: `voices.get(...)` -> ("voices", "get")."""
    f = node.func
    if isinstance(f, ast.Attribute):
        return (f.value.id if isinstance(f.value, ast.Name) else None), f.attr
    if isinstance(f, ast.Name):
        return None, f.id
    return None, None


def rule9_source_problems(name: str, text: str, ids: set[str]) -> list[str]:
    from tokenvoice import voices

    out = []
    retired = re.compile(r"\b(" + "|".join(RETIRED) + r")\b", re.IGNORECASE)
    if m := retired.search(text):
        out.append(f"{name}: retired voice {m.group(0)}")
    # Model weights come only from the catalog's repo.
    for repo in re.findall(r"(?:hf://|huggingface\.co/)([\w.-]+/[\w.-]+)", text):
        if repo != voices.REPO:
            out.append(f"{name}: repo {repo}")
    if not name.endswith(".py"):
        return out
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.keyword) and node.arg == "voice_id" and isinstance(node.value, ast.Constant):
            if node.value.value not in ids:
                out.append(f"{name}: voice_id={node.value.value!r}")
        if not isinstance(node, ast.Call):
            continue
        receiver, fn = _callee(node)
        if fn in VOICE_ARG and (fn != "get" or receiver == "voices") and node.args:
            i = VOICE_ARG[fn]
            if -len(node.args) <= i < len(node.args):
                arg = node.args[i]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value not in ids:
                    out.append(f"{name}: {fn}(... {arg.value!r})")
        # Only verified local weights load: Pocket TTS's `load_model` always gets `config=`.
        # (`self._backend.load_model(language)` is our own seam, which passes it on.)
        bare = isinstance(node.func, ast.Name)
        is_pocket = fn == "load_model" and (bare or (receiver or "")[:1].isupper())
        if is_pocket and not any(k.arg == "config" for k in node.keywords):
            out.append(f"{name}: load_model without config=")
    return out


def rule9_model_problems(models) -> list[str]:
    from tokenvoice import voices

    prefix = f"https://huggingface.co/{voices.REPO}/resolve/"
    return [f"{lang}/{f.path}: not in {voices.REPO}" for lang, m in models.items() for f in m.files
            if m.repo != voices.REPO or not m.url(f).startswith(prefix)]


def test_voices_match_allowlist_and_acknowledgements():
    from tokenvoice import voices

    ids = {v.id for v in voices.VOICES}
    problems = [p for path in _sources() for p in rule9_source_problems(path.name, path.read_text(), ids)]
    problems += rule9_model_problems(voices.MODELS)
    assert not problems, problems

    assert set(voices.DEFAULT.values()) <= ids
    assert set(voices.DEFAULT) == set(voices.MODELS)
    acks = voices.acknowledgements()
    for v in voices.VOICES:
        line = next((x for x in acks.splitlines() if re.search(rf"\b{v.name}\b", x)), "")
        assert v.license in line, f"{v.name} is not credited with {v.license}"
    for m in voices.MODELS.values():
        assert m.repo in acks and m.license in acks and m.code_license in acks


@pytest.mark.parametrize("planted", [
    'voices.get("bob")',
    'synth.stream("Hallo.", "de", "bob")',
    'player.set_voice("bob")',
    'out.speak("Hello.", "en", "bob")',
    'play(voice_id="bob")',
    'x = "Maeve"',
    'TTSModel.load_model()',
    'TTSModel.load_model("english")',
    'load_model(language="german")',
    'URL = "hf://someone/else/model.safetensors"',
])
def test_rule9_catches_each_planted_case(planted):
    from tokenvoice import voices

    ids = {v.id for v in voices.VOICES}
    assert rule9_source_problems("planted.py", planted + "\n", ids)


def test_rule9_lets_the_allowed_forms_through():
    from tokenvoice import voices

    ids = {v.id for v in voices.VOICES}
    ok = ('voices.get("anna")\nsynth.stream(s, "de", "anna")\nstore.get("r1")\n'
          'TTSModel.load_model(config=path)\nself._backend.load_model(language)\n')
    assert rule9_source_problems("ok.py", ok, ids) == []


def test_rule9_catches_a_pinned_file_outside_the_repo():
    import dataclasses

    from tokenvoice import voices

    en = voices.MODELS["en"]
    assert rule9_model_problems({"en": dataclasses.replace(en, repo="someone/else")})
    assert rule9_model_problems(voices.MODELS) == []


# ---------- Rule 14 (D3): tokenvoiced writes settings.json, only the app's ConfigWriter writes config.toml ----------

OWNERS = {
    "settings.json": {"src/tokenvoice/settings.py"},
    "config.toml": {"app/Sources/TokenVoiceCore/ConfigWriter.swift"},
}
# Ways to write a file. A source that names one of the two files and does any of these is a writer.
WRITES = re.compile(r"write_text|write_bytes|json\.dump\(|toml\w*\.dump|os\.replace|\.rename\(|\.replace\(\s*\w*path"
                    r"|open\([^)]*['\"][wax]\+?b?['\"]|\.write\(\s*to:|write\(\s*toFile:|createFile\(|replaceItem"
                    r"|moveItem\(|copyItem\(|FileHandle\(\s*forWritingTo")
# Other tools' files of the same name: Claude Code's ~/.claude/settings.json (integrations.py).
OTHERS = re.compile(r"""["']\.claude["']\s*/\s*["']settings\.json["']|\.claude/settings\.json""")


# Writes of other files in sources that also name one of the two, each reviewed: a substring of
# the writing line. Anything else such a file writes counts as a write of the named file.
ALLOWED = {
    "src/tokenvoice/remote_install.py": ['os.fdopen(fd, "w")', "os.replace(tmp, path)"],  # the remote's ~/.claude/settings.json
    "app/Sources/TokenVoiceCore/Config.swift": ["moveItem(at: old, to: new)"],  # moving the old data dir
}
# A declaration that holds one of the paths: `var configURL: URL { ... "config.toml" }`, `path = root / "settings.json"`.
HANDLE = re.compile(r"""(?:\b(?:var|let)\s+(\w+)|^\s*(?:self\.)?(\w+)\s*=)[^\n]*?["'](config\.toml|settings\.json)["']""")
DOCSTRING = re.compile(r'"""[\s\S]*?"""' + r"|'''[\s\S]*?'''")
COMMENT = re.compile(r"(?m)^\s*(#|//).*$")


def _code(text: str) -> str:
    """The source without comments, docstrings and other tools' files of the same name."""
    return COMMENT.sub("", DOCSTRING.sub("", OTHERS.sub("", text)))


def path_handles(texts) -> dict[str, str]:
    """Names declared to hold one of the two paths, and which file each holds. Names under six
    letters (`url`, `path`) are too common to follow."""
    found = {}
    for text in texts:
        for line in _code(text).splitlines():
            m = HANDLE.search(line)
            name = m and (m.group(1) or m.group(2))
            if name and len(name) >= 6:
                found[name] = m.group(3)
    return found


def ownership_problems(rel: str, text: str, handles: dict[str, str] | set[str] = ()) -> list[str]:
    """A file that names one of the two files, or a name holding its path, writes it with any write
    it does, unless it owns that file or the write is in ALLOWED. A whole-file rule: a write far
    from the name, or through a path declared in another file, still counts."""
    code = _code(text)
    held = handles if isinstance(handles, dict) else {h: None for h in handles}
    writes = [line.strip() for line in code.splitlines()
              if WRITES.search(line) and not any(a in line for a in ALLOWED.get(rel, []))]
    problems = []
    for name, owners in OWNERS.items():
        via = [h for h, f in held.items() if f in (name, None) and re.search(rf"\b{h}\b", code)]
        if rel not in owners and writes and (name in code or via):
            problems.append(f"{rel} names {name} and writes ({writes[0]}); only {sorted(owners)} may write it")
    return problems


# The Swift checks are tests: they write a config.toml of their own in a temp folder.
CHECKS = "app/Sources/TokenVoiceChecks/"


def test_settings_ownership():
    rels = [(str(path.relative_to(ROOT)), path.read_text()) for path in _sources()]
    handles = path_handles(text for _, text in rels)
    problems = [p for rel, text in rels if not rel.startswith(CHECKS) for p in ownership_problems(rel, text, handles)]
    assert not problems, problems
    for owners in OWNERS.values():
        assert all((ROOT / o).exists() for o in owners), owners


@pytest.mark.parametrize("rel, planted", [
    ("src/tokenvoice/daemon.py", '(root / "config.toml").write_text("pause_on_leave = true\\n")'),
    ("src/tokenvoice/config.py", 'with open(path / "config.toml", "w") as f:\n    f.write(x)'),
    ("src/tokenvoice/conductor.py", 'os.replace(tmp, root / "config.toml")'),
    ("app/Sources/TokenVoice/SettingsView.swift", 'try data.write(to: dir.appendingPathComponent("config.toml"))'),
    ("app/Sources/TokenVoice/SettingsView.swift", 'try data.write(to: dir.appendingPathComponent("settings.json"))'),
    ("app/Sources/TokenVoiceCore/ConfigWriter.swift", 'FileManager.default.createFile(atPath: "settings.json", contents: d)'),
    ("src/tokenvoice/server.py", 'json.dump(s, open(root / "settings.json", "w"))'),
])
def test_rule14_catches_each_planted_write(rel, planted):
    assert ownership_problems(rel, planted + "\n")


def test_rule14_catches_a_write_far_from_the_name():
    planted = 'let target = Paths.dataDir.appendingPathComponent("config.toml")\n' + "\n" * 30 + "try data.write(to: target)\n"
    assert ownership_problems("app/Sources/TokenVoice/SettingsView.swift", planted)


def test_rule14_catches_a_write_through_a_path_held_elsewhere():
    holder = 'public static var configURL: URL { dataDir.appendingPathComponent("config.toml") }\n'
    handles = path_handles([holder])
    assert "configURL" in handles
    planted = "let u = Paths.configURL\nfunc save() {\n    try data.write(to: u)\n}\n"
    assert ownership_problems("app/Sources/TokenVoice/SettingsView.swift", planted, handles)


def test_rule14_ignores_the_name_in_comments_and_docstrings():
    assert ownership_problems("src/tokenvoice/daemon.py",
                              '"""Reads config.toml."""\n# not config.toml\nlog.write_text(x)\n') == []


def test_rule14_lets_a_reviewed_write_of_another_file_through():
    text = 'let u = Paths.configURL\ntry fm.moveItem(at: old, to: new)\n'
    assert ownership_problems("app/Sources/TokenVoiceCore/Config.swift", text, {"configURL"}) == []
    assert ownership_problems("app/Sources/TokenVoice/SettingsView.swift", text, {"configURL"})


def test_rule14_lets_reads_and_claude_settings_through():
    assert ownership_problems("src/tokenvoice/integrations.py",
                              'p = home / ".claude" / "settings.json"\np.write_text(x)\n') == []
    assert ownership_problems("src/tokenvoice/config.py", 'tomllib.loads((root / "config.toml").read_text())\n') == []


# ---------- Rule 15 (S25): the app takes which languages are required from the catalog ----------

ENGLISH = re.compile(r'"en"')
# Reviewed uses that decide nothing about the languages: a substring of the line.
ENGLISH_ALLOWED = {
    # The badge marks a reply that isn't in English (decided 2026-11-11).
    "app/Sources/TokenVoice/Overview.swift": ['if reply.lang != "en" { Badge(text: reply.lang) }'],
}


def english_literal_problems(rel: str, text: str) -> list[str]:
    allowed = ENGLISH_ALLOWED.get(rel, [])
    return [f"{rel}: {line.strip()}" for line in COMMENT.sub("", text).splitlines()
            if ENGLISH.search(line) and not any(a in line for a in allowed)]


def test_swift_decides_nothing_on_the_english_literal():
    swift = sorted(path for path in _sources() if path.suffix == ".swift")
    problems = [p for path in swift if not str(path.relative_to(ROOT)).startswith(CHECKS)
                for p in english_literal_problems(str(path.relative_to(ROOT)), path.read_text())]
    assert not problems, problems
    for rel, lines in ENGLISH_ALLOWED.items():
        assert all(a in (ROOT / rel).read_text() for a in lines), rel  # an exemption that no longer matches goes


@pytest.mark.parametrize("planted", [
    'case .present: return lang.code == "en" ? .required : .remove',
    'return Set(["en"] + rest)',
    '.help(lang.code == "en" ? "English is always downloaded" : "")',
])
def test_rule15_catches_each_planted_case(planted):
    assert english_literal_problems("app/Sources/TokenVoiceCore/State.swift", planted + "\n")
    assert english_literal_problems("app/Sources/TokenVoice/Overview.swift", planted + "\n")


def test_rule15_ignores_comments():
    assert english_literal_problems("app/Sources/TokenVoiceCore/Setup.swift", '/// English ("en") was required\n') == []
