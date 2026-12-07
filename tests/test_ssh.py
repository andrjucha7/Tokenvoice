"""`tokenvoice ssh`: wrap interactive logins to registered hosts, hand everything else to ssh."""

import shlex

import pytest

from tokenvoice.hosts import Hosts
from tokenvoice.ssh import Handoff, Wrap, parse, plan

DEST = {"user": "switela", "hostname": "203.0.113.7", "port": 22}


@pytest.fixture
def hosts(tmp_path):
    h = Hosts(tmp_path / "hosts.json")
    h.add("switela", DEST)
    return h


def resolve(opts, dest):
    """Stands in for `ssh -G`: user@host or the ssh_config alias `vps`."""
    if dest == "vps":
        return {"user": "switela", "hostname": "203.0.113.7", "port": 22}
    user, _, host = dest.rpartition("@")
    port = 22
    if "-p" in opts:
        port = int(opts[opts.index("-p") + 1])
    return {"user": user or "me", "hostname": host, "port": port}


def go(argv, hosts, interactive=True):
    return plan(argv, hosts, resolve=resolve, interactive=interactive, local_port=8765, pick_port=lambda: 40123,
                new_id=lambda: "abc123")


def test_parse_splits_options_destination_and_command():
    assert parse(["-p", "2222", "-A", "switela@1.2.3.4", "ls", "-la"]) == (["-p", "2222", "-A"], "switela@1.2.3.4", ["ls", "-la"])
    assert parse(["-oPort=2222", "host"]) == (["-oPort=2222"], "host", [])
    assert parse(["-v"]) == (["-v"], None, [])


def test_registered_interactive_login_is_wrapped_with_a_loopback_tunnel(hosts):
    p = go(["switela@203.0.113.7"], hosts)
    assert isinstance(p, Wrap)
    assert p.host == "switela" and p.session_id == "abc123"
    a = p.argv
    assert a[0] == "ssh" and "-t" in a
    assert a[a.index("-R") + 1] == "127.0.0.1:40123:127.0.0.1:8765"
    assert a[a.index("-o") + 1] == "ExitOnForwardFailure=yes"
    assert a[-2] == "switela@203.0.113.7"
    remote = shlex.split(a[-1])
    assert remote[:2] == ["exec", "env"]
    assert "TOKENVOICE_SESSION=abc123" in remote
    assert "TOKENVOICE_PORT=40123" in remote
    assert "TOKENVOICE_HOST=switela" in remote
    assert remote[-2:] == ["$SHELL", "-l"]


def test_ssh_config_alias_is_matched_through_ssh_G(hosts):
    assert isinstance(go(["vps"], hosts), Wrap)


def test_user_options_are_kept(hosts):
    p = go(["-A", "-i", "key", "switela@203.0.113.7"], hosts)
    assert p.argv[p.argv.index("-i") + 1] == "key" and "-A" in p.argv


@pytest.mark.parametrize("argv", [
    ["root@203.0.113.7"],                       # same server, other user: not registered
    ["switela@198.51.100.9"],                   # unknown host
    ["-p", "2222", "switela@203.0.113.7"],      # other port
    ["switela@203.0.113.7", "uptime"],          # remote command
    ["-N", "switela@203.0.113.7"],
    ["-T", "switela@203.0.113.7"],
    ["-f", "switela@203.0.113.7"],
    ["-W", "localhost:80", "switela@203.0.113.7"],
    ["-O", "check", "switela@203.0.113.7"],
    ["-G", "switela@203.0.113.7"],
    ["-V"],
    ["-Q", "cipher"],
    [],
])
def test_everything_else_goes_to_ssh_unchanged(hosts, argv):
    p = go(argv, hosts)
    assert isinstance(p, Handoff) and p.argv == ["ssh", *argv]


def test_non_interactive_use_goes_to_ssh_unchanged(hosts):
    p = go(["switela@203.0.113.7"], hosts, interactive=False)
    assert isinstance(p, Handoff) and p.argv == ["ssh", "switela@203.0.113.7"]


def test_unresolvable_destination_goes_to_ssh(hosts):
    def broken(opts, dest):
        return None

    p = plan(["switela@203.0.113.7"], hosts, resolve=broken, interactive=True, local_port=8765,
             pick_port=lambda: 40123, new_id=lambda: "abc123")
    assert isinstance(p, Handoff)
