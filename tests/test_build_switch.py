"""S19: remote capture (agents on a VPS over `tokenvoice ssh`, D4) is in dev builds and out of the
release until M7. `tokenvoice.build.REMOTE_HOSTS` is the one switch: the repo's copy is the dev
build's and has it on; scripts/release.sh writes the release's copy with it off, and the release
check refuses a bundle where it is on (tests/test_release_check.py)."""

import threading

import pytest

from tokenvoice import build, cli, daemon
from tokenvoice.conductor import Conductor
from tokenvoice.hosts import Hosts
from tokenvoice.player import ManualOut, Player
from tokenvoice.server import make_server
from tokenvoice.settings import SettingsFile
from tokenvoice.store import Store
from tokenvoice.synth import ToneSynth
from test_remote_server import DEST, TOKEN, open_remote_session, req

REMOTE_COMMANDS = [["ssh", "switela@203.0.113.7"], ["ssh", "-p", "2222", "-V"], ["remote", "list"],
                   ["remote", "setup", "-p", "2222", "--name", "vps", "switela@203.0.113.7"],
                   ["remote", "forget", "switela"]]


@pytest.fixture
def release(monkeypatch):
    monkeypatch.setattr(build, "REMOTE_HOSTS", False)


@pytest.fixture
def never_run(monkeypatch):
    """Fails the test if the CLI hands over to the remote-host code."""
    import tokenvoice.remote as remote
    import tokenvoice.ssh as ssh

    monkeypatch.setattr(ssh, "main", lambda *a: pytest.fail("tokenvoice ssh ran"))
    monkeypatch.setattr(remote, "main", lambda *a: pytest.fail("tokenvoice remote ran"))


def test_the_repo_is_the_dev_build():
    assert build.REMOTE_HOSTS is True


# ---------- the CLI ----------

@pytest.mark.parametrize("argv", REMOTE_COMMANDS, ids=" ".join)
def test_a_release_has_no_ssh_or_remote_command(release, never_run, argv, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2
    assert f"invalid choice: '{argv[0]}'" in capsys.readouterr().err


def test_a_release_help_names_no_remote_command(release, capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert "ssh" not in out and "remote" not in out, out


def test_a_release_keeps_the_local_commands(release, monkeypatch):
    sent = []
    monkeypatch.setattr(cli, "call", lambda method, path, body=None: sent.append((method, path, body)) or {"ok": True})
    assert cli.main(["toggle"]) == 0
    assert sent == [("POST", "/command", {"action": "toggle"})]


def test_a_dev_build_keeps_remote_list(monkeypatch):
    import tokenvoice.remote as remote

    seen = []
    monkeypatch.setattr(remote, "main", lambda a: seen.append(a.action) or 0)
    assert cli.main(["remote", "list"]) == 0
    assert seen == ["list"]


def test_a_dev_build_help_names_ssh_and_remote(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert "ssh" in out and "remote" in out


# ---------- tokenvoiced ----------

@pytest.fixture
def registered(tmp_path):
    """A host registered by a dev build on this Mac, and its token."""
    return Hosts(tmp_path / "hosts.json").add("switela", DEST)


def serve(tmp_path):
    player = Player(ToneSynth(), ManualOut())
    conductor = Conductor(player, Store(tmp_path / "store"), SettingsFile(tmp_path / "store"))
    httpd = make_server(conductor, TOKEN, 0, hosts=daemon.make_hosts(tmp_path), clock=lambda: 1000.0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


@pytest.fixture
def httpd(tmp_path):
    servers = []
    yield lambda: servers.append(serve(tmp_path)) or servers[-1]
    for s in servers:
        s.shutdown()
        s.server_close()


def test_a_release_daemon_reads_no_hosts(release, tmp_path, registered):
    assert daemon.make_hosts(tmp_path) is None


def test_a_release_daemon_refuses_a_host_token_and_lists_no_hosts(release, registered, httpd):
    server = httpd()
    open_remote_session(server)
    assert req(server, "POST", "/session/r1/prompt", {}, token=registered)[0] == 401
    assert req(server, "POST", "/session/r1/reply", {"text": "hi"}, token=registered)[0] == 401
    status, state = req(server, "GET", "/state")
    assert status == 200 and state["hosts"] == []
    assert state["sessions"][0]["replies"] == []


def test_a_dev_daemon_lets_its_hosts_in(registered, httpd):
    server = httpd()
    open_remote_session(server)
    assert req(server, "POST", "/session/r1/reply", {"text": "hi"}, token=registered)[0] == 200
    assert req(server, "GET", "/state")[1]["hosts"] == ["switela"]
