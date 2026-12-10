"""GET /state is a contract with the Swift app: app/Fixtures/state.json is the sample both
sides check. Here the conductor's real output must have the fixture's keys, and every
non-null value must have the fixture's JSON type; the Swift checks decode the same file."""

import json
import sys
from pathlib import Path

from tokenvoice.conductor import Dismiss, Focus, Revoke
from tokenvoice.hosts import Hosts
from tokenvoice.models import Downloader, Models
from tokenvoice.integrations import display
from tokenvoice.server import AdapterVersions, Unwrapped, route
from test_conductor import World

FIXTURE = Path(__file__).resolve().parents[1] / "app" / "Fixtures" / "state.json"


def kind(v):
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    return type(v).__name__


def diff(real, sample, path="state"):
    """Mismatches between a real state and the fixture (null in real is always allowed)."""
    if real is None:
        return []
    if kind(real) != kind(sample):
        return [f"{path}: {kind(real)} here, {kind(sample)} in the fixture"]
    if isinstance(real, dict):
        out = [f"{path}: keys differ: {sorted(set(real) ^ set(sample))}"] if set(real) != set(sample) else []
        for k in set(real) & set(sample):
            out += diff(real[k], sample[k], f"{path}.{k}")
        return out
    if isinstance(real, list) and real and sample:
        return [e for item in real for e in diff(item, sample[0], f"{path}[]")]
    return []


def test_fixture_values_are_all_set():
    # A null in the fixture would leave that field's type unchecked on both sides.
    def nulls(v, path):
        if v is None:
            return [path]
        if isinstance(v, dict):
            return [p for k, x in v.items() for p in nulls(x, f"{path}.{k}")]
        if isinstance(v, list):
            return [p for x in v for p in nulls(x, f"{path}[]")]
        return []

    assert nulls(json.loads(FIXTURE.read_text()), "state") == []


def test_real_state_matches_fixture(tmp_path):
    w = World(tmp_path)
    w.start("a", "b")
    w.reply("b", "Held reply for b.")
    w.send(Focus("a", True))
    w.reply("a")
    w.start("c")
    w.send(Revoke("c"))
    w.start("d")
    w.reply("d", "Dismissed reply.")
    w.send(Dismiss("d"))
    hosts = Hosts(tmp_path / "hosts.json")
    hosts.add("switela", {"user": "switela", "hostname": "203.0.113.7", "port": 22})
    seen = AdapterVersions()
    seen.saw("hook/1", "claude")
    from test_models import catalog

    downloader = Downloader(Models(tmp_path / "models", catalog=catalog()[0]))
    class Ig:  # the aliases are in place: the session ran in a window opened before them
        home = tmp_path
        rc_path = tmp_path / ".zshrc"

        def aliases(self):
            return "installed", self.rc_path

        def shown(self, path):
            return display(path, self.home)

    unwrapped = Unwrapped()
    unwrapped.saw("claude", "terminal", 0)
    st = route(w.c, "GET", "/state", {}, 0, hosts=hosts, adapters=seen, downloader=downloader,
               integrations=Ig(), unwrapped=unwrapped)
    assert st["unwrapped"]["rc"] == "~/.zshrc"
    assert st["models"] and st["adapters"] and st["now_playing"]["sentence"] is not None and st["sessions"][0]["replies"] and st["revoking"]
    assert st["dismissed"][0]["replies"]
    assert diff(json.loads(json.dumps(st)), json.loads(FIXTURE.read_text())) == []


def test_diff_catches_type_drift():
    assert diff({"sentence": 1}, {"sentence": "text"}) == ["state.sentence: number here, str in the fixture"]


def test_state_reports_the_synth_status(tmp_path):
    w = World(tmp_path)
    st = route(w.c, "GET", "/state", {}, 0)
    assert st["synth"] == w.player.synth.status() == {"en": "ready", "de": "ready", "es": "ready", "fr": "ready"}


# ---------- S8b: GET /integrations and the install / uninstall answers ----------

INTEGRATIONS = FIXTURE.with_name("integrations.json")


def test_integrations_fixture_values_are_all_set():
    def nulls(v):
        if isinstance(v, dict):
            return any(nulls(x) for x in v.values())
        if isinstance(v, list):
            return any(nulls(x) for x in v)
        return v is None

    assert not nulls(json.loads(INTEGRATIONS.read_text()))


def test_real_integration_answers_match_fixture(tmp_path):
    from tokenvoice import integrations
    from tokenvoice.integrations import Bundle, Integrations

    home = tmp_path / "home"
    for d in (".claude", ".pi"):
        (home / d).mkdir(parents=True)
    (home / ".codex").mkdir()
    (home / ".codex" / "hooks.json").write_text("{not json")
    cli = tmp_path / "cli"
    cli.write_text("#!/bin/sh\n")
    ig = Integrations(home, tmp_path / "data", Bundle(integrations.HOOK, integrations.PI_EXTENSION, cli, Path(sys.executable)),
                      shell="/bin/zsh", path_env="/usr/bin")
    sample = json.loads(INTEGRATIONS.read_text())
    installed = route(None, "POST", "/integrations/install", {"items": ["claude", "pi"]}, 0, integrations=ig)
    assert installed["changed"] and installed["items"][0]["version"]
    assert diff(json.loads(json.dumps(installed)), sample, "install") == []
    status = route(None, "GET", "/integrations", {}, 0, integrations=ig)
    assert diff(status, {"items": sample["items"]}, "status") == []
    (home / ".pi" / "agent" / "extensions" / "tokenvoice.ts").write_text("// edited\n")
    removed = route(None, "POST", "/integrations/uninstall", {}, 0, integrations=ig)
    assert removed["skipped"]  # the edited Pi copy is left alone
    assert diff(json.loads(json.dumps(removed)), sample, "uninstall") == []
    assert {i["state"] for i in sample["items"]} <= {"installed", "missing", "update needed", "edited"}


CAUSES = FIXTURE.parent / "unwrapped-causes.json"


def test_tokenvoiced_reports_exactly_the_unwrapped_causes_the_app_knows(tmp_path):
    # S27: the app shows nothing for a cause it doesn't know, so a renamed or new cause would hide
    # the hint without a word. TokenVoiceChecks gives every cause in the same file a hint.
    seen = set()
    for where in Unwrapped.PLACES:
        for state in ("installed", "missing", "update needed", "edited"):
            class Ig:
                def aliases(self, state=state):
                    return state, tmp_path / ".zshrc"

                def shown(self, path):
                    return display(path, tmp_path)

            u = Unwrapped()
            u.saw("claude", where, 0)
            seen.add(u.state(Ig())["cause"])
    assert seen == set(json.loads(CAUSES.read_text()))
