"""Fitness #13: tokenvoiced accepts what the shipped adapters send (D5, D6).

Each case is a list of requests an adapter made, replayed through a real tokenvoiced:
- the previous versions, recorded once into `tests/fixtures/adapters/` (no version header);
- the current hook in Claude and Codex mode, wrapped and in desktop mode (S6), unwrapped in a
  terminal (S27), and the current
  Pi extension, recorded live by running them against a capturing server, so a payload change
  shows up here at once.

Before bumping an adapter's version, record its current output as a new fixture.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tokenvoice.conductor import Conductor
from tokenvoice.player import ManualOut, Player
from tokenvoice.server import make_server
from tokenvoice.store import Store
from tokenvoice.settings import SettingsFile
from tokenvoice.synth import ToneSynth

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures" / "adapters"
HOOK = REPO / "hooks" / "tokenvoice_hook.py"
PI_EXT = REPO / "integrations" / "pi" / "tokenvoice.ts"
BUN = shutil.which("bun") or str(Path.home() / ".bun" / "bin" / "bun")
KEY = "k3y"
SID = "s1"


# ---------- recording ----------

def _capture():
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            if not self.path.startswith(("/session/", "/unwrapped")):  # another local process probing the port
                self.send_error(404)
                return
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"method": "POST", "path": self.path,
                         "adapter": self.headers.get("X-TokenVoice-Adapter"), "body": body})
            data = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, seen


def record_hook(harness, tmp_path, desktop=False):
    """Wrapped: a local and a remote turn. Desktop: one turn in Claude desktop or Codex Desktop."""
    httpd, seen = _capture()
    (tmp_path / "token").write_text(KEY)
    rollout = tmp_path / "rollout.jsonl"
    rollout.write_text(json.dumps({"type": "session_meta", "payload": {"originator": "codex_work_desktop"}}) + "\n")
    try:
        for host in ((None,) if desktop else (None, "vps")):
            env = {**os.environ, "TOKENVOICE_HOME": str(tmp_path), "TOKENVOICE_SESSION": SID,
                   "TOKENVOICE_PORT": str(httpd.server_address[1])}
            for name in ("TOKENVOICE_HOST", "CLAUDE_CODE_ENTRYPOINT"):
                env.pop(name, None)
            if host:
                env["TOKENVOICE_HOST"] = host
            extra = {}
            if desktop:
                del env["TOKENVOICE_SESSION"]
                env["CLAUDE_CODE_ENTRYPOINT"] = "claude-desktop"
                extra = {"session_id": SID, "transcript_path": str(rollout)}
            for payload in ({"hook_event_name": "UserPromptSubmit", "prompt": "run the tests", **extra},
                            {"hook_event_name": "Stop", "cwd": "/srv/app",
                             "last_assistant_message": "Done. Tests pass.", **extra}):
                subprocess.run([sys.executable, str(HOOK), "--harness", harness],
                               input=json.dumps(payload), text=True, env=env, timeout=5, check=True)
    finally:
        httpd.shutdown()
        httpd.server_close()
    return seen


def record_pi(tmp_path):
    out = tmp_path / "pi.json"
    run = subprocess.run([BUN, str(FIXTURES / "record_pi.ts"), str(PI_EXT), str(out)],
                         capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    return json.loads(out.read_text())["requests"]


def fixture(name):
    return json.loads((FIXTURES / name).read_text())["requests"]


# ---------- replaying ----------

@pytest.fixture
def srv(tmp_path):
    conductor = Conductor(Player(ToneSynth(), ManualOut()), Store(tmp_path), SettingsFile(tmp_path))
    httpd = make_server(conductor, KEY, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def send(httpd, method, path, data, adapter=None):
    headers = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}
    if adapter:
        headers["X-TokenVoice-Adapter"] = adapter
    r = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}{path}",
                               data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=2) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def replay(httpd, harness, requests, register=True):
    """Replay the requests; without `register`, the adapter's own first request must open the session."""
    assert requests, "the adapter sent nothing"
    if register:
        assert send(httpd, "POST", "/session", json.dumps({"id": SID, "cwd": "/x/app", "harness": harness}).encode())[0] == 200
    for r in requests:
        code, res = send(httpd, r["method"], r["path"], json.dumps(r["body"]).encode(), r["adapter"])
        assert code == 200, (r, res)
    state = send(httpd, "GET", "/state", None)[1]
    assert [s["id"] for s in state["sessions"]] == [SID]
    return state["adapters"]


CASES = {
    "claude_hook.py (hook/1)": ("claude", lambda tmp: fixture("hook-1.json"), True),
    "tokenvoice_hook.py (hook/2)": ("claude", lambda tmp: fixture("hook-2.json"), True),
    "tokenvoice_hook.py (hook/3)": ("claude", lambda tmp: fixture("hook-3.json"), True),
    "pi extension (pi/1)": ("pi", lambda tmp: fixture("pi-1.json"), True),
    "tokenvoice_hook.py --harness claude": ("claude", lambda tmp: record_hook("claude", tmp), False),
    "tokenvoice_hook.py --harness codex": ("codex", lambda tmp: record_hook("codex", tmp), False),
    "tokenvoice_hook.py --harness claude, desktop": ("claude", lambda tmp: record_hook("claude", tmp, True), False),
    "tokenvoice_hook.py --harness codex, desktop": ("codex", lambda tmp: record_hook("codex", tmp, True), False),
    "pi extension (current)": ("pi", record_pi, False),
}


@pytest.mark.parametrize("name", list(CASES))
def test_tokenvoiced_accepts_what_each_adapter_sends(srv, tmp_path, name):
    harness, record, outdated = CASES[name]
    if record is record_pi and not Path(BUN).exists():
        pytest.skip("bun not installed")
    requests = record(tmp_path)
    assert {r["path"].rsplit("/", 1)[1] for r in requests} == {"prompt", "reply"}
    assert any("meta" in r["body"] for r in requests), "no remote reply was recorded"
    desktop = name.endswith("desktop")
    [entry] = replay(srv, harness, requests, register=not desktop)
    assert entry["harness"] == harness and entry["update_needed"] is outdated


def test_the_current_adapters_say_their_version(tmp_path):
    from tokenvoice.server import CURRENT_ADAPTERS

    assert {r["adapter"] for r in record_hook("codex", tmp_path)} == {f"hook/{CURRENT_ADAPTERS['hook']}"}


def test_only_an_unparseable_payload_is_refused(srv):
    assert send(srv, "POST", "/session", json.dumps({"id": SID, "cwd": "/x", "harness": "claude"}).encode())[0] == 200
    assert send(srv, "POST", f"/session/{SID}/reply", b"{not json", "hook/2")[0] == 400
    assert send(srv, "POST", f"/session/{SID}/reply", json.dumps({"text": "Hi.", "new_field": 1}).encode(), "hook/9")[0] == 200


CURRENT = {name: case for name, case in CASES.items() if not case[2]}


@pytest.mark.parametrize("name", list(CURRENT))
def test_each_current_adapter_sends_the_version_tokenvoiced_calls_current(tmp_path, name):
    # Bumping an adapter's VERSION without CURRENT_ADAPTERS (or the reverse) goes red here.
    from tokenvoice.server import CURRENT_ADAPTERS, HARNESS_ADAPTER

    harness, record, _ = CURRENT[name]
    if record is record_pi and not Path(BUN).exists():
        pytest.skip("bun not installed")
    adapter = HARNESS_ADAPTER[harness]
    assert {r["adapter"] for r in record(tmp_path)} == {f"{adapter}/{CURRENT_ADAPTERS[adapter]}"}


@pytest.mark.skipif(sys.platform != "darwin", reason="the hook reports an unwrapped session only on macOS")
@pytest.mark.parametrize("harness", ["claude", "codex"])
def test_tokenvoiced_accepts_the_unwrapped_report_of_the_current_hook(tmp_path, harness):
    # S27: outside `tokenvoice run`, the hook's prompt posts /unwrapped; tokenvoiced must take it.
    from tokenvoice import integrations
    from tokenvoice.integrations import Bundle, Integrations

    httpd, seen = _capture()
    (tmp_path / "token").write_text(KEY)
    rollout = tmp_path / "rollout.jsonl"
    rollout.write_text(json.dumps({"type": "session_meta", "payload": {"originator": "codex-tui"}}) + "\n")
    env = {**os.environ, "TOKENVOICE_HOME": str(tmp_path), "TOKENVOICE_PORT": str(httpd.server_address[1])}
    for name in ("TOKENVOICE_SESSION", "TOKENVOICE_HOST", "CLAUDE_CODE_ENTRYPOINT"):
        env.pop(name, None)
    payload = {"hook_event_name": "UserPromptSubmit", "prompt": "run the tests", "session_id": SID,
               "transcript_path": str(rollout)}
    try:
        subprocess.run([sys.executable, str(HOOK), "--harness", harness],
                       input=json.dumps(payload), text=True, env=env, timeout=5, check=True)
    finally:
        httpd.shutdown()
        httpd.server_close()
    [r] = seen
    assert r["path"] == "/unwrapped" and r["body"] == {"harness": harness, "where": "terminal"}

    home = tmp_path / "home"
    home.mkdir()
    cli = tmp_path / "bin" / "tokenvoice"
    cli.parent.mkdir()
    cli.write_text("#!/bin/sh\n")
    ig = Integrations(home, tmp_path / "data", Bundle(integrations.HOOK, integrations.PI_EXTENSION, cli, Path(sys.executable)),
                      shell="/bin/zsh", path_env="/usr/bin")
    conductor = Conductor(Player(ToneSynth(), ManualOut()), Store(tmp_path), SettingsFile(tmp_path))
    real = make_server(conductor, KEY, 0, integrations=ig)
    threading.Thread(target=real.serve_forever, daemon=True).start()
    try:
        assert send(real, r["method"], r["path"], json.dumps(r["body"]).encode(), r["adapter"])[0] == 200
        assert send(real, "GET", "/state", None)[1]["unwrapped"]["harness"] == harness
    finally:
        real.shutdown()
        real.server_close()
