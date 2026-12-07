"""`tokenvoice remote setup|forget|list`. The installer that runs on the VPS is tested here
against a temp HOME, through the same `python3 -` pipe ssh would use."""

import json
import os
import stat
import subprocess
import sys

import pytest

from tokenvoice import remote
from tokenvoice.hosts import Hosts
from tokenvoice.remote_install import install_remote

DEST = {"user": "switela", "hostname": "203.0.113.7", "port": 22}
HOOK_SRC = "print('hook')\n"
PI_SRC = "export default function () {}\n"


def payload(token="tok-1"):
    return {"token": token, "hook": HOOK_SRC, "pi_extension": PI_SRC}


def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir(mode=0o755)
    os.chmod(h, 0o755)
    return h


# ---------- the installer on the VPS ----------

def test_installs_hook_and_token_privately(home):
    res = install_remote(str(home), payload(), python="/usr/bin/python3")
    data = home / ".local" / "share" / "tokenvoice"
    assert mode(data) == 0o700
    assert (data / "token").read_text() == "tok-1"
    assert mode(data / "token") == 0o600
    assert (data / "hooks" / "tokenvoice_hook.py").read_text() == HOOK_SRC
    assert res["claude_settings"] == str(home / ".claude" / "settings.json")


def test_merges_hooks_into_existing_settings_with_a_backup(home):
    claude = home / ".claude"
    claude.mkdir(mode=0o700)
    mine = {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "notify-send done"}]}]}}
    (claude / "settings.json").write_text(json.dumps(mine))
    install_remote(str(home), payload(), python="/usr/bin/python3")
    s = json.loads((claude / "settings.json").read_text())
    assert json.loads((claude / "settings.json.bak").read_text()) == mine
    assert s["model"] == "opus"
    stop = [h["command"] for e in s["hooks"]["Stop"] for h in e["hooks"]]
    assert stop[0] == "notify-send done"
    assert any(c.endswith("tokenvoice_hook.py --harness claude") for c in stop)
    prompt = [h["command"] for e in s["hooks"]["UserPromptSubmit"] for h in e["hooks"]]
    assert len(prompt) == 1 and prompt[0].endswith("tokenvoice_hook.py --harness claude")


def test_rerun_updates_files_rotates_token_and_does_not_duplicate_hooks(home):
    install_remote(str(home), payload("tok-1"), python="/usr/bin/python3")
    install_remote(str(home), payload("tok-2"), python="/usr/bin/python3")
    assert (home / ".local" / "share" / "tokenvoice" / "token").read_text() == "tok-2"
    s = json.loads((home / ".claude" / "settings.json").read_text())
    for event in ("Stop", "UserPromptSubmit"):
        cmds = [h["command"] for e in s["hooks"][event] for h in e["hooks"]]
        assert sum("tokenvoice_hook.py" in c for c in cmds) == 1


def test_setup_replaces_the_old_claude_hook_entry_and_file(home):
    # Hosts set up before S5 run hooks/claude_hook.py; setup moves them to the new hook.
    claude = home / ".claude"
    claude.mkdir(mode=0o700)
    old_hook = home / ".local" / "share" / "tokenvoice" / "hooks" / "claude_hook.py"
    old_hook.parent.mkdir(parents=True)
    old_hook.write_text("old")
    old = {"type": "command", "command": f"/usr/bin/python3 {old_hook}", "timeout": 2}
    mine = {"type": "command", "command": "notify-send done"}
    (claude / "settings.json").write_text(json.dumps({"hooks": {
        "Stop": [{"hooks": [mine, old]}], "UserPromptSubmit": [{"hooks": [old]}]}}))
    install_remote(str(home), payload(), python="/usr/bin/python3")
    s = json.loads((claude / "settings.json").read_text())
    for event in ("Stop", "UserPromptSubmit"):
        cmds = [h["command"] for e in s["hooks"][event] for h in e["hooks"]]
        assert not any("claude_hook.py" in c for c in cmds)
        assert sum("tokenvoice_hook.py --harness claude" in c for c in cmds) == 1
    assert "notify-send done" in [h["command"] for e in s["hooks"]["Stop"] for h in e["hooks"]]
    assert not old_hook.exists()


def test_installs_pi_extension_only_where_pi_is(home):
    assert install_remote(str(home), payload(), python="/usr/bin/python3")["pi_extension"] is None
    (home / ".pi").mkdir()
    res = install_remote(str(home), payload(), python="/usr/bin/python3")
    assert (home / ".pi" / "agent" / "extensions" / "tokenvoice.ts").read_text() == PI_SRC
    assert res["pi_extension"]


@pytest.mark.parametrize("where", ["home", ".claude"])
def test_refuses_a_group_or_world_writable_home_or_claude_dir(home, where):
    target = home if where == "home" else home / ".claude"
    target.mkdir(exist_ok=True)
    os.chmod(target, 0o777 if where == ".claude" else 0o775)
    with pytest.raises(PermissionError):
        install_remote(str(home), payload(), python="/usr/bin/python3")
    assert not (home / ".local" / "share" / "tokenvoice" / "token").exists()


def test_refuses_settings_that_are_not_json(home):
    (home / ".claude").mkdir(mode=0o700)
    (home / ".claude" / "settings.json").write_text("{oops")
    with pytest.raises(ValueError):
        install_remote(str(home), payload(), python="/usr/bin/python3")
    assert (home / ".claude" / "settings.json").read_text() == "{oops"


def test_program_runs_through_python_stdin_like_over_ssh(home):
    program = remote.installer_program(payload("tok-9"))
    assert "tok-9" in program  # the token travels on stdin, never in argv
    r = subprocess.run([sys.executable, "-"], input=program, capture_output=True, text=True,
                       env={"HOME": str(home), "PATH": os.environ["PATH"]}, timeout=10)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1])["ok"] is True
    assert (home / ".local" / "share" / "tokenvoice" / "token").read_text() == "tok-9"


def test_program_reports_a_refusal_as_json(home):
    os.chmod(home, 0o777)
    r = subprocess.run([sys.executable, "-"], input=remote.installer_program(payload()), capture_output=True,
                       text=True, env={"HOME": str(home), "PATH": os.environ["PATH"]}, timeout=10)
    res = json.loads(r.stdout.strip().splitlines()[-1])
    assert res["ok"] is False and "writable" in res["error"]


# ---------- the Mac side ----------

class FakeSsh:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def __call__(self, argv, stdin):
        self.calls.append((argv, stdin))
        return self.result


def setup(tmp_path, runner, name=None):
    hosts = Hosts(tmp_path / "hosts.json")
    res = remote.setup(["switela@203.0.113.7"], name, hosts, run_ssh=runner, resolve=lambda o, d: dict(DEST))
    return hosts, res


def test_setup_registers_the_host_with_the_token_it_installed(tmp_path):
    ssh = FakeSsh((0, json.dumps({"ok": True, "claude_settings": "/home/switela/.claude/settings.json",
                                  "pi_extension": None}), ""))
    hosts, res = setup(tmp_path, ssh)
    argv, stdin = ssh.calls[0]
    assert argv == ["ssh", "-T", "switela@203.0.113.7", "python3 -"]
    token = next(line for line in stdin.splitlines() if line.startswith("PAYLOAD = "))
    tok = json.loads(json.loads(token[len("PAYLOAD = "):]))["token"]
    assert not any(tok in a for a in argv)
    assert hosts.match_token(tok) == "switela"
    assert hosts.find("switela", "203.0.113.7", 22) == "switela"
    assert res["name"] == "switela"


def test_setup_takes_a_name(tmp_path):
    hosts, res = setup(tmp_path, FakeSsh((0, json.dumps({"ok": True, "pi_extension": None}), "")), name="vps")
    assert hosts.names() == ["vps"] and res["name"] == "vps"


@pytest.mark.parametrize("result,needle", [
    ((127, "", "bash: python3: command not found"), "python3"),
    ((0, json.dumps({"ok": False, "error": "/home/switela is group- or world-writable"}), ""), "writable"),
    ((255, "", "ssh: connect to host 203.0.113.7 port 22: Connection refused"), "Connection refused"),
])
def test_failed_setup_registers_nothing(tmp_path, result, needle):
    hosts = Hosts(tmp_path / "hosts.json")
    with pytest.raises(remote.SetupError, match=needle):
        remote.setup(["switela@203.0.113.7"], None, hosts, run_ssh=FakeSsh(result), resolve=lambda o, d: dict(DEST))
    assert hosts.names() == []


def test_rerun_rotates_the_token(tmp_path):
    ok = (0, json.dumps({"ok": True, "pi_extension": None}), "")
    s1, s2 = FakeSsh(ok), FakeSsh(ok)
    hosts = Hosts(tmp_path / "hosts.json")
    remote.setup(["switela@203.0.113.7"], None, hosts, run_ssh=s1, resolve=lambda o, d: dict(DEST))
    remote.setup(["switela@203.0.113.7"], None, hosts, run_ssh=s2, resolve=lambda o, d: dict(DEST))

    def tok(call):
        line = next(x for x in call[1].splitlines() if x.startswith("PAYLOAD = "))
        return json.loads(json.loads(line[len("PAYLOAD = "):]))["token"]

    old, new = tok(s1.calls[0]), tok(s2.calls[0])
    assert hosts.match_token(old) is None and hosts.match_token(new) == "switela"


def test_ssh_alias_is_added_once(tmp_path):
    zshrc = tmp_path / ".zshrc"
    zshrc.write_text("export A=1\n")
    assert remote.has_ssh_alias(zshrc) is False
    remote.add_ssh_alias(zshrc)
    remote.add_ssh_alias(zshrc)
    assert zshrc.read_text().count("alias ssh='tokenvoice ssh'") == 1
    assert zshrc.read_text().startswith("export A=1\n")
    assert remote.has_ssh_alias(zshrc) is True
