"""S8a: what tokenvoiced does at launch: download missing models in the background, then warm
the synth; under the app's supervisor, refresh outdated adapter copies first (D19)."""

import threading

from tokenvoice import voices
from tokenvoice.daemon import refresh_integrations, start_models
from tokenvoice.integrations import Report


class FakeModels:
    """English and German, 100 bytes each."""

    def __init__(self, present=False, fail=None, gate=None, chosen=(), required=("en",)):
        self.catalog = {x: voices.Model(name, required=x in required) for x, name in (("en", "english"), ("de", "german"))}
        self.have = set(self.catalog) if present else set()
        self.chosen = set(chosen)  # begun before the daemon last quit
        self.fail = fail
        self.gate = gate
        self.ensured = 0

    def present(self, lang=None):
        return lang in self.have if lang else self.have == set(self.catalog)

    def begin(self, lang):
        self.chosen.add(lang)

    def started(self, lang):
        return lang in self.have or lang in self.chosen

    def remove(self, lang):
        self.have.discard(lang)
        self.chosen.discard(lang)

    def total_bytes(self, langs=None):
        return 100 * len(langs or self.catalog)

    def downloaded_bytes(self, lang=None):
        return 100 if self.present(lang) else 0

    def ensure(self, progress=None, langs=None):
        if self.gate:
            self.gate.wait(5)
        self.ensured += 1
        if self.fail:
            raise self.fail
        for done in (40, 100):
            if progress:
                progress(done, 100)
        self.have |= set(langs)


class FakeSynth:
    def __init__(self, warm_fails=False):
        self.calls = []
        self.warm_fails = warm_fails

    def reset(self):
        self.calls.append("reset")

    def unload(self, lang):
        self.calls.append(f"unload {lang}")

    def warm(self, lang):
        self.calls.append(f"warm {lang}")
        if self.warm_fails:
            raise RuntimeError("no audio device")


def test_present_models_warm_at_once_and_download_nothing():
    models, synth = FakeModels(present=True), FakeSynth()
    d = start_models(models, synth)
    assert synth.calls == ["warm en"]
    assert models.ensured == 0
    assert d.state()["state"] == "present"


def test_a_fresh_install_waits_for_the_onboarding_to_choose():
    models, synth = FakeModels(), FakeSynth()
    d = start_models(models, synth)
    d.join(5)
    assert models.ensured == 0 and synth.calls == []
    assert d.state()["state"] == "missing"


def test_unfinished_models_download_in_the_background_then_warm():
    gate = threading.Event()
    models, synth = FakeModels(gate=gate, chosen=("en", "de")), FakeSynth()
    d = start_models(models, synth)
    assert d.state()["state"] == "downloading"  # start_models returned before the download ended
    assert synth.calls == []
    gate.set()
    d.join(5)
    st = d.state()
    assert {k: st[k] for k in ("state", "done_bytes", "total_bytes", "error")} == \
        {"state": "present", "done_bytes": 200, "total_bytes": 200, "error": None}
    assert synth.calls == ["reset", "warm en", "reset"]  # English warms; German loads on first use


def test_a_failed_download_is_reported_and_a_retry_warms():
    models, synth = FakeModels(fail=OSError("network is unreachable"), chosen=("en", "de")), FakeSynth()
    d = start_models(models, synth)
    d.join(5)
    assert d.state()["state"] == "failed" and "unreachable" in d.state()["error"]
    assert synth.calls == []
    models.fail = None
    assert d.start() is True
    d.join(5)
    assert synth.calls == ["reset", "warm en", "reset"]


def test_a_warm_up_failure_after_the_download_keeps_the_daemon_up():
    models, synth = FakeModels(chosen=("en", "de")), FakeSynth(warm_fails=True)
    d = start_models(models, synth)
    d.join(5)
    assert d.state()["state"] == "present"
    assert synth.calls == ["reset", "warm en", "reset"]  # German still downloaded after the failed warm-up


def test_a_removed_language_is_unloaded_and_not_downloaded_again():
    models, synth = FakeModels(present=True), FakeSynth()
    d = start_models(models, synth)
    d.remove("de")
    assert synth.calls == ["warm en", "unload de"]
    d2 = start_models(models, FakeSynth())
    d2.join(5)
    assert models.ensured == 0 and d2.state()["languages"]["de"]["state"] == "missing"


class FakeIntegrations:
    def __init__(self, fail=False):
        self.refreshed = 0
        self.fail = fail

    def refresh(self):
        self.refreshed += 1
        if self.fail:
            raise OSError("disk full")
        return Report()


def test_refresh_runs_under_the_supervisor_only():
    ig = FakeIntegrations()
    refresh_integrations(ig, {"TOKENVOICE_SUPERVISED": "1"})
    assert ig.refreshed == 1
    refresh_integrations(ig, {})
    refresh_integrations(ig, {"TOKENVOICE_SUPERVISED": "0"})
    assert ig.refreshed == 1


def test_a_failed_refresh_does_not_stop_the_daemon():
    ig = FakeIntegrations(fail=True)
    refresh_integrations(ig, {"TOKENVOICE_SUPERVISED": "1"})
    assert ig.refreshed == 1


def test_a_skipped_refresh_is_logged(caplog):
    from pathlib import Path

    class Skipping(FakeIntegrations):
        def refresh(self):
            super().refresh()
            return Report(skipped=[(Path("/h/tokenvoice_hook.py"), "the bundled hook is missing")])

    with caplog.at_level("WARNING"):
        refresh_integrations(Skipping(), {"TOKENVOICE_SUPERVISED": "1"})
    assert "the bundled hook is missing" in caplog.text


def test_every_required_language_warms_whichever_it_is():
    synth = FakeSynth()
    start_models(FakeModels(present=True, required=("en", "de")), synth)
    assert synth.calls == ["warm en", "warm de"]
    synth = FakeSynth()
    d = start_models(FakeModels(chosen=("de",), required=("de",)), synth)
    d.join(5)
    assert synth.calls == ["reset", "warm de"]  # German is the required one; English, optional, isn't fetched
