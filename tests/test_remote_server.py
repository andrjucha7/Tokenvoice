"""Remote hosts: a VPS gets its own token that can only post prompts and replies for the
sessions the Mac wrapper opened for that host."""

import json
import os
import stat
import threading
import urllib.error
import urllib.request

import pytest

from tokenvoice.conductor import Conductor
from tokenvoice.hosts import Hosts
from tokenvoice.player import ManualOut, Player
from tokenvoice.server import make_server
from tokenvoice.store import Store
from tokenvoice.settings import SettingsFile
from tokenvoice.synth import ToneSynth

TOKEN = "mac-token"
DEST = {"user": "switela", "hostname": "203.0.113.7", "port": 22}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    hosts = Hosts(tmp_path / "hosts.json")
    host_token = hosts.add("switela", DEST)
    other_token = hosts.add("other", {"user": "x", "hostname": "198.51.100.1", "port": 22})
    clock = Clock()
    player = Player(ToneSynth(), ManualOut())
    conductor = Conductor(player, Store(tmp_path / "store"), SettingsFile(tmp_path / "store"))
    httpd = make_server(conductor, TOKEN, 0, hosts=hosts, clock=clock)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield {"httpd": httpd, "hosts": hosts, "host": host_token, "other": other_token, "clock": clock}
    httpd.shutdown()
    httpd.server_close()


def req(httpd, method, path, body=None, token=TOKEN):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(
        f"http://127.0.0.1:{httpd.server_address[1]}{path}", data=data, method=method,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(r, timeout=2) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def open_remote_session(httpd, sid="r1", host="switela"):
    """What the Mac-side `tokenvoice ssh` wrapper posts with the Mac token."""
    meta = {"remote_host": host, "terminal": "pane", "pane_id": "P1", "tty": "/dev/ttys009"}
    assert req(httpd, "POST", "/session", {"id": sid, **meta})[0] == 200
    assert req(httpd, "POST", f"/session/{sid}/focus", {"focused": True, "meta": meta})[0] == 200


# ---------- registry ----------

def test_registry_stores_only_a_hash_of_the_token(tmp_path):
    hosts = Hosts(tmp_path / "hosts.json")
    tok = hosts.add("switela", DEST)
    raw = (tmp_path / "hosts.json").read_text()
    assert tok not in raw
    assert stat.S_IMODE(os.stat(tmp_path / "hosts.json").st_mode) == 0o600
    assert hosts.match_token(tok) == "switela"
    assert hosts.match_token("nope") is None


def test_registry_finds_host_by_destination_and_forget_revokes(tmp_path):
    hosts = Hosts(tmp_path / "hosts.json")
    tok = hosts.add("switela", DEST)
    assert hosts.find(user="switela", hostname="203.0.113.7", port=22) == "switela"
    assert hosts.find(user="root", hostname="203.0.113.7", port=22) is None
    assert hosts.forget("switela") is True
    assert hosts.match_token(tok) is None
    assert hosts.names() == []


def test_rerunning_add_rotates_the_token(tmp_path):
    hosts = Hosts(tmp_path / "hosts.json")
    old = hosts.add("switela", DEST)
    new = hosts.add("switela", DEST)
    assert old != new
    assert hosts.match_token(old) is None and hosts.match_token(new) == "switela"


def test_a_running_server_sees_a_forget_from_another_process(tmp_path):
    a, b = Hosts(tmp_path / "hosts.json"), Hosts(tmp_path / "hosts.json")
    tok = a.add("switela", DEST)
    assert b.match_token(tok) == "switela"
    a.forget("switela")
    assert b.match_token(tok) is None


# ---------- scope ----------

@pytest.mark.parametrize("method,path", [
    ("GET", "/state"), ("GET", "/health"), ("POST", "/command"), ("POST", "/session"), ("DELETE", "/session/r1"),
    ("POST", "/session/r1/focus"), ("POST", "/voice"), ("POST", "/mute"), ("POST", "/speed"),
    ("POST", "/volume"), ("POST", "/open/abc"),
    ("GET", "/integrations"), ("POST", "/integrations/install"), ("POST", "/integrations/uninstall"),
    ("POST", "/models/download"), ("POST", "/unwrapped"),
])
def test_host_token_is_refused_outside_prompt_and_reply(env, method, path):
    open_remote_session(env["httpd"])
    assert req(env["httpd"], method, path, {"action": "pause", "id": "x"}, token=env["host"])[0] == 403


def test_host_can_post_prompt_and_reply_for_its_own_session(env):
    httpd = env["httpd"]
    open_remote_session(httpd)
    assert req(httpd, "POST", "/session/r1/prompt", {}, token=env["host"])[0] == 200
    code, _ = req(httpd, "POST", "/session/r1/reply",
                  {"text": "Done. Tests pass.", "meta": {"cwd": "/srv/app", "branch": "main", "harness": "claude"}},
                  token=env["host"])
    assert code == 200
    s = req(httpd, "GET", "/state")[1]["sessions"][0]
    assert s["label"] == "app · main · Claude · switela"
    assert s["replies"][0]["title"]


def test_host_cannot_post_for_local_or_other_hosts_sessions(env):
    httpd = env["httpd"]
    assert req(httpd, "POST", "/session", {"id": "local", "cwd": "/x/PA", "terminal": "pane"})[0] == 200
    open_remote_session(httpd, sid="theirs", host="other")
    for sid in ("local", "theirs", "unknown"):
        assert req(httpd, "POST", f"/session/{sid}/reply", {"text": "hi"}, token=env["host"])[0] == 403
        assert req(httpd, "POST", f"/session/{sid}/prompt", {}, token=env["host"])[0] == 403


def test_host_cannot_change_jump_targets_or_host_name(env):
    httpd = env["httpd"]
    open_remote_session(httpd)
    evil = {"tty": "/dev/ttys001", "terminal": "terminal", "pane_id": "EVIL", "bundle_id": "com.evil",
            "remote_host": "other", "cwd": "/srv/app"}
    assert req(httpd, "POST", "/session/r1/reply", {"text": "hi", "meta": evil}, token=env["host"])[0] == 200
    conductor_meta = env["httpd"].conductor.session_meta("r1")
    assert conductor_meta["tty"] == "/dev/ttys009"
    assert conductor_meta["pane_id"] == "P1"
    assert conductor_meta["terminal"] == "pane"
    assert conductor_meta["remote_host"] == "switela"
    assert "bundle_id" not in conductor_meta or conductor_meta["bundle_id"] is None
    assert conductor_meta["cwd"] == "/srv/app"


def test_reply_after_the_ssh_session_closed_is_dropped(env):
    httpd = env["httpd"]
    open_remote_session(httpd)
    assert req(httpd, "DELETE", "/session/r1")[0] == 200
    assert req(httpd, "POST", "/session/r1/reply", {"text": "late"}, token=env["host"])[0] == 403


def test_host_reply_over_50_kb_is_refused(env):
    open_remote_session(env["httpd"])
    assert req(env["httpd"], "POST", "/session/r1/reply", {"text": "x" * 50_001}, token=env["host"])[0] == 413


def test_host_replies_are_rate_limited(env):
    httpd = env["httpd"]
    open_remote_session(httpd)
    codes = [req(httpd, "POST", "/session/r1/reply", {"text": f"reply {i}"}, token=env["host"])[0] for i in range(11)]
    assert codes[:10] == [200] * 10
    assert codes[10] == 429
    env["clock"].t += 61
    assert req(httpd, "POST", "/session/r1/reply", {"text": "later"}, token=env["host"])[0] == 200


def test_forgotten_host_is_refused(env):
    httpd = env["httpd"]
    open_remote_session(httpd)
    env["hosts"].forget("switela")
    assert req(httpd, "POST", "/session/r1/prompt", {}, token=env["host"])[0] == 401


def test_state_lists_registered_hosts_for_the_mac(env):
    assert sorted(req(env["httpd"], "GET", "/state")[1]["hosts"]) == ["other", "switela"]


# ---------- adapter versions per host (S8a) ----------

def remote_post(httpd, path, token, adapter=None):
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    if adapter:
        headers["X-TokenVoice-Adapter"] = adapter
    body = json.dumps({"text": "Done.", "meta": {"harness": "claude"}}).encode()
    r = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}{path}", data=body,
                               method="POST", headers=headers)
    with urllib.request.urlopen(r, timeout=2) as resp:
        return resp.status


def test_an_old_hook_on_a_host_does_not_hide_the_macs_current_one(env):
    httpd = env["httpd"]
    assert req(httpd, "POST", "/session", {"id": "mac", "harness": "claude"})[0] == 200
    r = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}/session/mac/prompt", data=b"{}",
                               method="POST", headers={"Authorization": f"Bearer {TOKEN}", "X-TokenVoice-Adapter": "hook/4"})
    urllib.request.urlopen(r, timeout=2).close()
    open_remote_session(httpd)
    assert remote_post(httpd, "/session/r1/reply", env["host"]) == 200  # an old hook sends no header
    adapters = req(httpd, "GET", "/state")[1]["adapters"]
    assert adapters == [
        {"harness": "claude", "adapter": "hook", "version": 4, "update_needed": False, "host": "local"},
        {"harness": "claude", "adapter": "hook", "version": 1, "update_needed": True, "host": "switela"},
    ]
