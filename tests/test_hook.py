import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "tokenvoice_hook.py"
spec = importlib.util.spec_from_file_location("tokenvoice_hook", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def entry(kind, content):
    return json.dumps({"type": kind, "message": {"role": kind, "content": content}})


def write_transcript(path, *lines):
    path.write_text("\n".join(lines) + "\n")
    return str(path)


# ---------- transcript fallback ----------

def test_final_answer_after_tool_use(tmp_path):
    t = write_transcript(
        tmp_path / "t.jsonl",
        entry("user", "fix it"),
        entry("assistant", [{"type": "text", "text": "Let me look."}, {"type": "tool_use", "id": "1", "name": "Read", "input": {}}]),
        entry("user", [{"type": "tool_result", "tool_use_id": "1", "content": "x"}]),
        entry("assistant", [{"type": "thinking", "thinking": "hmm"}]),
        entry("assistant", [{"type": "text", "text": "Fixed the bug."}]),
        entry("assistant", [{"type": "text", "text": "Tests pass."}]),
    )
    assert hook.reply_from_transcript(t) == "Fixed the bug.\n\nTests pass."


def test_plain_string_content_and_junk_lines(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", entry("user", "hi"), "not json", entry("assistant", "Hello!"))
    assert hook.reply_from_transcript(t) == "Hello!"


def test_no_reply_after_last_prompt(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", entry("assistant", [{"type": "text", "text": "old"}]), entry("user", "new"))
    assert hook.reply_from_transcript(t) is None


def test_missing_transcript():
    assert hook.reply_from_transcript("/nope/t.jsonl") is None


def test_payload_prefers_last_assistant_message(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", entry("assistant", "from transcript"))
    assert hook.reply_text({"last_assistant_message": "direct", "transcript_path": t}) == "direct"
    assert hook.reply_text({"transcript_path": t}) == "from transcript"


# ---------- end to end against a fake tokenvoiced ----------

class Fake(BaseHTTPRequestHandler):
    seen: list = []
    adapters: list = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        Fake.seen.append((self.path, self.headers.get("Authorization"), json.loads(body or b"{}")))
        Fake.adapters.append(self.headers.get("X-TokenVoice-Adapter"))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


@pytest.fixture
def tokenvoiced(tmp_path):
    Fake.seen = []
    Fake.adapters = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    (tmp_path / "token").write_text("tok")
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def run_hook(payload, env, harness="claude"):
    argv = ["/usr/bin/python3", str(HOOK)] + (["--harness", harness] if harness else [])
    t = time.time()
    r = subprocess.run(argv, input=json.dumps(payload), env=env, capture_output=True, text=True, timeout=5)
    return r, time.time() - t


def base_env(tmp_path, port, sid="s1"):
    env = {"PATH": os.environ["PATH"], "TOKENVOICE_HOME": str(tmp_path), "TOKENVOICE_PORT": str(port)}
    if sid:
        env["TOKENVOICE_SESSION"] = sid
    return env


HARNESSES = ["claude", "codex"]


@pytest.mark.parametrize("harness", HARNESSES)
def test_stop_posts_reply(tokenvoiced, tmp_path, harness):
    r, _ = run_hook({"hook_event_name": "Stop", "last_assistant_message": "Done."},
                    base_env(tmp_path, tokenvoiced.server_address[1]), harness)
    assert r.returncode == 0 and r.stdout == ""
    assert Fake.seen == [("/session/s1/reply", "Bearer tok", {"text": "Done."})]


@pytest.mark.parametrize("harness", HARNESSES)
def test_prompt_posts_prompt(tokenvoiced, tmp_path, harness):
    r, _ = run_hook({"hook_event_name": "UserPromptSubmit", "prompt": "hi"},
                    base_env(tmp_path, tokenvoiced.server_address[1]), harness)
    assert r.returncode == 0 and r.stdout == ""
    assert Fake.seen == [("/session/s1/prompt", "Bearer tok", {})]


@pytest.mark.parametrize("harness", HARNESSES)
def test_every_request_carries_the_adapter_version(tokenvoiced, tmp_path, harness):
    env = base_env(tmp_path, tokenvoiced.server_address[1])
    run_hook({"hook_event_name": "UserPromptSubmit"}, env, harness)
    run_hook({"hook_event_name": "Stop", "last_assistant_message": "Done."}, env, harness)
    assert Fake.adapters == ["hook/4", "hook/4"]


@pytest.mark.parametrize("harness", HARNESSES)
def test_unwrapped_session_does_nothing(tokenvoiced, tmp_path, harness):
    r, _ = run_hook({"hook_event_name": "Stop", "last_assistant_message": "x"},
                    base_env(tmp_path, tokenvoiced.server_address[1], sid=None), harness)
    assert r.returncode == 0 and Fake.seen == []


@pytest.mark.parametrize("message", [None, "", "   "])
def test_codex_stop_without_a_message_posts_nothing(tokenvoiced, tmp_path, message):
    # Codex's transcript isn't Claude's format, so there is no fallback to read.
    t = write_transcript(tmp_path / "t.jsonl", entry("assistant", "from transcript"))
    r, _ = run_hook({"hook_event_name": "Stop", "last_assistant_message": message, "transcript_path": t},
                    base_env(tmp_path, tokenvoiced.server_address[1]), "codex")
    assert r.returncode == 0 and Fake.seen == []


def test_claude_stop_without_a_message_reads_the_transcript(tokenvoiced, tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", entry("assistant", "from transcript"))
    run_hook({"hook_event_name": "Stop", "last_assistant_message": None, "transcript_path": t},
             base_env(tmp_path, tokenvoiced.server_address[1]), "claude")
    assert Fake.seen == [("/session/s1/reply", "Bearer tok", {"text": "from transcript"})]


def test_without_harness_it_is_claude(tokenvoiced, tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", entry("assistant", "from transcript"))
    run_hook({"hook_event_name": "Stop", "transcript_path": t}, base_env(tmp_path, tokenvoiced.server_address[1]), None)
    assert Fake.seen == [("/session/s1/reply", "Bearer tok", {"text": "from transcript"})]


def test_an_unknown_harness_sends_nothing(tokenvoiced, tmp_path):
    r, _ = run_hook({"hook_event_name": "Stop", "last_assistant_message": "x"},
                    base_env(tmp_path, tokenvoiced.server_address[1]), "gemini")
    assert r.returncode == 0 and r.stdout == "" and Fake.seen == []


@pytest.mark.parametrize("stdin", ["{not json", "", "[]"])
def test_bad_input_exits_zero(tmp_path, stdin):
    r = subprocess.run([sys.executable, str(HOOK)], input=stdin, env=base_env(tmp_path, 1), capture_output=True, text=True, timeout=5)
    assert r.returncode == 0


def test_tokenvoiced_down_exits_zero_fast(tmp_path):
    (tmp_path / "token").write_text("tok")
    r, dt = run_hook({"hook_event_name": "Stop", "last_assistant_message": "x"}, base_env(tmp_path, 1))
    assert r.returncode == 0 and dt < 1.0


# ---------- on a remote host (inside `tokenvoice ssh`) ----------

def test_data_dir_follows_the_platform(monkeypatch, tmp_path):
    monkeypatch.delenv("TOKENVOICE_HOME", raising=False)
    monkeypatch.setattr(hook.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(hook.sys, "platform", "linux")
    assert hook._data_dir() == tmp_path / ".local" / "share" / "tokenvoice"
    monkeypatch.setattr(hook.sys, "platform", "darwin")
    assert hook._data_dir() == tmp_path / "Library" / "Application Support" / "TokenVoice"


@pytest.mark.parametrize("harness", HARNESSES)
def test_remote_reply_carries_cwd_branch_and_harness(tokenvoiced, tmp_path, harness):
    repo = tmp_path / "app"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    env = {**base_env(tmp_path, tokenvoiced.server_address[1]), "TOKENVOICE_HOST": "switela"}
    r, _ = run_hook({"hook_event_name": "Stop", "last_assistant_message": "Done.", "cwd": str(repo)}, env, harness)
    assert r.returncode == 0
    assert Fake.seen == [("/session/s1/reply", "Bearer tok",
                          {"text": "Done.", "meta": {"cwd": str(repo), "branch": "main", "harness": harness}})]


def test_local_reply_sends_no_meta(tokenvoiced, tmp_path):
    run_hook({"hook_event_name": "Stop", "last_assistant_message": "Done.", "cwd": str(tmp_path)},
             base_env(tmp_path, tokenvoiced.server_address[1]))
    assert Fake.seen == [("/session/s1/reply", "Bearer tok", {"text": "Done."})]


# ---------- desktop mode: Claude desktop's Code tab and Codex Desktop (spike S6) ----------

CLAUDE_APP = "com.anthropic.claudefordesktop"
CODEX_APP = "com.openai.codex"
SID = "9b2e7c1a-4f00-4c1e-9d35-1a2b3c4d5e6f"


def rollout(tmp_path, originator):
    """A Codex rollout whose first line is its session_meta, as Codex writes it."""
    first = {"type": "session_meta", "payload": {"id": SID, "originator": originator, "source": "vscode"}}
    return write_transcript(tmp_path / "rollout.jsonl", json.dumps(first), json.dumps({"type": "event_msg"}))


def desktop_env(tmp_path, port, entrypoint=None):
    env = base_env(tmp_path, port, sid=None)
    if entrypoint:
        env["CLAUDE_CODE_ENTRYPOINT"] = entrypoint
    return env


def both_events(env, harness, **payload):
    base = {"session_id": SID, **payload}
    run_hook({"hook_event_name": "UserPromptSubmit", "prompt": "hi", **base}, env, harness)
    r, _ = run_hook({"hook_event_name": "Stop", "last_assistant_message": "Done.", **base}, env, harness)
    return r


def desktop_requests(app, harness, cwd):
    meta = {"app": app, "harness": harness, "cwd": cwd, "live": True}
    return [(f"/session/{SID}/prompt", "Bearer tok", {"meta": meta}),
            (f"/session/{SID}/reply", "Bearer tok", {"text": "Done.", "meta": meta})]


@pytest.mark.parametrize("entrypoint", ["claude-desktop", "claude-desktop-3p"])
def test_claude_desktop_speaks_under_its_own_session_id(tokenvoiced, tmp_path, entrypoint):
    env = desktop_env(tmp_path, tokenvoiced.server_address[1], entrypoint)
    r = both_events(env, "claude", cwd=str(tmp_path))
    assert r.returncode == 0 and r.stdout == ""
    assert Fake.seen == desktop_requests(CLAUDE_APP, "claude", str(tmp_path))
    assert Fake.adapters == ["hook/4", "hook/4"]


@pytest.mark.parametrize("originator", ["codex_work_desktop", "Codex Desktop"])
def test_codex_desktop_speaks_under_its_own_session_id(tokenvoiced, tmp_path, originator):
    env = desktop_env(tmp_path, tokenvoiced.server_address[1])
    r = both_events(env, "codex", cwd=str(tmp_path), transcript_path=rollout(tmp_path, originator))
    assert r.returncode == 0 and r.stdout == ""
    assert Fake.seen == desktop_requests(CODEX_APP, "codex", str(tmp_path))


def test_desktop_meta_carries_the_branch(tokenvoiced, tmp_path):
    repo = tmp_path / "app"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    env = desktop_env(tmp_path, tokenvoiced.server_address[1], "claude-desktop")
    both_events(env, "claude", cwd=str(repo))
    assert [body["meta"]["branch"] for _, _, body in Fake.seen] == ["main", "main"]


def spoken(seen):
    return [path for path, _, _ in seen if path.startswith("/session/")]


@pytest.mark.parametrize("entrypoint", [None, "cli", "sdk-py", "claude-vscode"])
def test_an_unwrapped_claude_never_speaks(tokenvoiced, tmp_path, entrypoint):
    r = both_events(desktop_env(tmp_path, tokenvoiced.server_address[1], entrypoint), "claude", cwd=str(tmp_path))
    assert r.returncode == 0 and r.stdout == "" and spoken(Fake.seen) == []


@pytest.mark.parametrize("originator", ["codex-tui", "codex_exec", "codex_vscode", None, 7])
def test_an_unwrapped_codex_never_speaks(tokenvoiced, tmp_path, originator):
    env = desktop_env(tmp_path, tokenvoiced.server_address[1])
    r = both_events(env, "codex", cwd=str(tmp_path), transcript_path=rollout(tmp_path, originator))
    assert r.returncode == 0 and r.stdout == "" and spoken(Fake.seen) == []


# ---------- S27: an unwrapped prompt says so, without its text ----------

@pytest.mark.parametrize("entrypoint, where", [(None, "terminal"), ("cli", "terminal"),
                                               ("claude-vscode", "ide"), ("claude-jetbrains", "ide")])
def test_an_unwrapped_claude_prompt_posts_unwrapped(tokenvoiced, tmp_path, entrypoint, where):
    both_events(desktop_env(tmp_path, tokenvoiced.server_address[1], entrypoint), "claude", cwd=str(tmp_path))
    assert Fake.seen == [("/unwrapped", "Bearer tok", {"harness": "claude", "where": where})]
    assert Fake.adapters == ["hook/4"]


@pytest.mark.parametrize("originator, where", [("codex-tui", "terminal"), ("codex_cli_rs", "terminal"),
                                               ("codex_vscode", "ide")])
def test_an_unwrapped_codex_prompt_posts_unwrapped(tokenvoiced, tmp_path, originator, where):
    env = desktop_env(tmp_path, tokenvoiced.server_address[1])
    both_events(env, "codex", cwd=str(tmp_path), transcript_path=rollout(tmp_path, originator))
    assert Fake.seen == [("/unwrapped", "Bearer tok", {"harness": "codex", "where": where})]


def test_an_unwrapped_prompt_without_a_session_id_still_posts_unwrapped(tokenvoiced, tmp_path):
    run_hook({"hook_event_name": "UserPromptSubmit", "prompt": "hi"},
             desktop_env(tmp_path, tokenvoiced.server_address[1]), "claude")
    assert Fake.seen == [("/unwrapped", "Bearer tok", {"harness": "claude", "where": "terminal"})]


@pytest.mark.parametrize("entrypoint", ["sdk-py", "sdk-ts", "local-agent"])
def test_the_sdk_posts_nothing(tokenvoiced, tmp_path, entrypoint):
    both_events(desktop_env(tmp_path, tokenvoiced.server_address[1], entrypoint), "claude", cwd=str(tmp_path))
    assert Fake.seen == []


@pytest.mark.parametrize("originator", ["codex_exec", None, 7])
def test_codex_exec_or_an_unknown_originator_posts_nothing(tokenvoiced, tmp_path, originator):
    env = desktop_env(tmp_path, tokenvoiced.server_address[1])
    both_events(env, "codex", cwd=str(tmp_path), transcript_path=rollout(tmp_path, originator))
    assert Fake.seen == []


def test_a_wrapped_prompt_does_not_post_unwrapped(tokenvoiced, tmp_path):
    run_hook({"hook_event_name": "UserPromptSubmit", "prompt": "hi"}, base_env(tmp_path, tokenvoiced.server_address[1]))
    assert [path for path, _, _ in Fake.seen] == ["/session/s1/prompt"]


def test_off_macos_an_unwrapped_prompt_posts_nothing(monkeypatch):
    # A remote host's hook has no Mac to show the hint on (and its token can't post it).
    posted = []
    monkeypatch.setattr(hook, "_post", lambda path, body: posted.append(path))
    monkeypatch.delenv("TOKENVOICE_SESSION", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
    monkeypatch.setattr(hook.sys, "stdin", __import__("io").StringIO('{"hook_event_name": "UserPromptSubmit"}'))
    monkeypatch.setattr(hook.sys, "platform", "linux")
    hook.main(["--harness", "claude"])
    assert posted == []
    monkeypatch.setattr(hook.sys, "stdin", __import__("io").StringIO('{"hook_event_name": "UserPromptSubmit"}'))
    monkeypatch.setattr(hook.sys, "platform", "darwin")
    hook.main(["--harness", "claude"])
    assert posted == ["/unwrapped"]


@pytest.mark.parametrize("path", [None, "/nope/rollout.jsonl", "junk"])
def test_codex_without_a_readable_rollout_stays_silent(tokenvoiced, tmp_path, path):
    if path == "junk":
        path = write_transcript(tmp_path / "junk.jsonl", "not json")
    r = both_events(desktop_env(tmp_path, tokenvoiced.server_address[1]), "codex", transcript_path=path)
    assert r.returncode == 0 and Fake.seen == []


@pytest.mark.parametrize("sid", [None, "", 42, "a/b", "x" * 129])
def test_a_desktop_event_without_a_usable_session_id_stays_silent(tokenvoiced, tmp_path, sid):
    env = desktop_env(tmp_path, tokenvoiced.server_address[1], "claude-desktop")
    run_hook({"hook_event_name": "Stop", "last_assistant_message": "Done.", "session_id": sid}, env, "claude")
    assert Fake.seen == []


def test_the_wrapper_wins_over_a_desktop_signal(tokenvoiced, tmp_path):
    env = {**base_env(tmp_path, tokenvoiced.server_address[1]), "CLAUDE_CODE_ENTRYPOINT": "claude-desktop"}
    run_hook({"hook_event_name": "Stop", "last_assistant_message": "Done.", "session_id": SID}, env, "claude")
    assert Fake.seen == [("/session/s1/reply", "Bearer tok", {"text": "Done."})]


def test_every_desktop_app_the_hook_names_has_a_label():
    # The hook can't import tokenvoice (stdlib only, fitness #7), so the two lists are kept by hand.
    from tokenvoice.conductor import APP_NAMES

    assert set(hook.APPS.values()) == set(APP_NAMES)
