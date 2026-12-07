"""PocketSynth: the catalog's voices through Kyutai Pocket TTS.

The first group runs everywhere against a fake backend. The `pocket` group runs the real
model and is skipped unless `tokenvoice models` has downloaded the English model.
"""

import os

import numpy as np
import pytest

from tokenvoice import voices
from tokenvoice.synth import PocketSynth, SynthUnavailable


class FakeModel:
    sample_rate = 24000

    def __init__(self, language):
        self.language = language

    def get_state_for_audio_prompt(self, url):
        return url

    def generate_audio_stream(self, state, text, copy_state=True, stop=None):
        # One chunk whose value identifies the model and voice it came from.
        yield np.full(len(text), hash((self.language, state)) % 1000 / 1000, dtype=np.float32)


class ThreadedModel(FakeModel):
    """Like Pocket TTS 4.x: generation runs on its own thread until `stop` is set, so
    closing the stream early leaves it running unless the synth stops and drains it."""

    def __init__(self, language):
        super().__init__(language)
        self.ended = []  # how each generation ended

    def generate_audio_stream(self, state, text, copy_state=True, stop=None):
        try:
            for _ in range(10):
                if stop is not None and stop.is_set():
                    self.ended.append("stopped")
                    return
                yield np.zeros(4, dtype=np.float32)
            self.ended.append("finished")
        except GeneratorExit:
            self.ended.append("abandoned")  # the real generation thread would keep going
            raise


class FakeBackend:
    def __init__(self, broken=(), model=FakeModel, gate=None):
        self.broken = set(broken)
        self.loaded = []
        self.seeds = []
        self.model = model
        self.gate = gate or {}  # language -> threading.Event its load waits for

    def load_model(self, language):
        if language in self.gate:
            self.gate[language].wait(5)
        if language in self.broken:
            raise OSError(f"{language} weights not found")
        self.loaded.append(language)
        return self.model(language)

    def voice_url(self, language, name):
        return f"{language}/{name}"

    def seed(self, n):
        self.seeds.append(n)


def audio(synth, sentence, lang, voice_id):
    return np.concatenate(list(synth.stream(sentence, lang, voice_id)))


def test_warm_loads_the_language_asked_for_only():
    b = FakeBackend()
    s = PocketSynth(backend=b)
    s.warm("de")
    assert b.loaded == ["german"]


def test_a_language_tokenvoice_doesnt_speak_is_read_in_the_first_required_one(monkeypatch):
    monkeypatch.setattr(voices, "PREVIEW", "de")  # as if German were the first required language
    b = FakeBackend()
    s = PocketSynth(backend=b)
    audio(s, "Hallo.", "xx", "jane")
    assert b.loaded == ["german"]


def test_warm_loads_english_only_and_status_says_so():
    b = FakeBackend()
    s = PocketSynth(backend=b)
    none = {"en": "not loaded", "de": "not loaded", "es": "not loaded", "fr": "not loaded"}
    assert s.status() == none
    s.warm("en")
    assert b.loaded == ["english"]
    assert s.status() == {**none, "en": "ready"}


def test_german_loads_on_the_first_german_sentence():
    b = FakeBackend()
    s = PocketSynth(backend=b)
    s.warm("en")
    audio(s, "Hallo.", "de", "jane")
    assert b.loaded == ["english", "german"]
    assert s.status()["de"] == "ready"


def test_each_voice_sounds_different_and_unknown_voices_fall_back_to_the_default():
    s = PocketSynth(backend=FakeBackend())
    jane, anna = audio(s, "Hello.", "en", "jane"), audio(s, "Hello.", "en", "anna")
    assert not np.array_equal(jane, anna)
    assert np.array_equal(audio(s, "Hello.", "en", "cosette"), jane)


def test_every_sentence_is_seeded():
    b = FakeBackend()
    s = PocketSynth(backend=b)
    audio(s, "One.", "en", "jane")
    audio(s, "Two.", "en", "jane")
    assert len(b.seeds) == 2 and len(set(b.seeds)) == 1


def test_missing_english_model_raises_unavailable_and_status_reports_it():
    s = PocketSynth(backend=FakeBackend(broken={"english"}))
    with pytest.raises(SynthUnavailable, match="english weights not found"):
        audio(s, "Hello.", "en", "jane")
    assert s.status()["en"].startswith("unavailable: ")


def test_missing_german_model_raises_unavailable_instead_of_reading_it_in_english():
    b = FakeBackend(broken={"german"})
    s = PocketSynth(backend=b)
    with pytest.raises(SynthUnavailable, match="german"):
        audio(s, "Hallo.", "de", "jane")
    assert "english" not in b.loaded
    assert s.status()["de"].startswith("unavailable: ")


def test_a_stream_closed_early_stops_its_generation_before_the_next_sentence():
    # A cancelled render closes the stream mid-sentence. Generation must stop and finish
    # under the run lock, or it keeps drawing from the global RNG during the next sentence.
    s = PocketSynth(backend=FakeBackend(model=ThreadedModel))
    stream = s.stream("Hello there.", "en", "jane")
    next(stream)
    stream.close()
    model, _ = s._loaded["en"]
    assert model.ended == ["stopped"]
    audio(s, "Next.", "en", "jane")
    assert model.ended == ["stopped", "finished"]


def test_english_keeps_speaking_while_german_loads():
    import threading

    german_may_load = threading.Event()
    s = PocketSynth(backend=FakeBackend(gate={"german": german_may_load}))
    s.warm("en")
    loading = threading.Thread(target=audio, args=(s, "Hallo.", "de", "jane"), daemon=True)
    loading.start()
    try:
        english = threading.Thread(target=audio, args=(s, "Hello.", "en", "jane"), daemon=True)
        english.start()
        english.join(1.0)
        assert not english.is_alive(), "an English sentence waited for the German model"
    finally:
        german_may_load.set()
        loading.join(5)
    assert s.status()["de"] == "ready"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_a_failed_load_is_retried_after_30_s_not_before():
    b = FakeBackend(broken={"english"})
    clock = Clock()
    s = PocketSynth(backend=b, clock=clock)
    with pytest.raises(SynthUnavailable):
        audio(s, "Hello.", "en", "jane")
    b.broken.clear()  # the weights arrive
    clock.t += 29
    with pytest.raises(SynthUnavailable):
        audio(s, "Hello.", "en", "jane")
    assert b.loaded == []
    clock.t += 2
    assert audio(s, "Hello.", "en", "jane").size
    assert s.status()["en"] == "ready"


def test_reset_retries_at_once_after_a_download():
    b = FakeBackend(broken={"english", "german"})
    s = PocketSynth(backend=b, clock=Clock())
    with pytest.raises(SynthUnavailable):
        s.warm("en")
    b.broken.clear()
    s.reset()
    assert set(s.status().values()) == {"not loaded"}
    s.warm("en")
    assert s.status()["en"] == "ready"


def test_unload_drops_a_removed_language_so_it_loads_again():
    b = FakeBackend()
    s = PocketSynth(backend=b)
    audio(s, "Bonjour.", "fr", "jane")
    s.unload("fr")
    assert s.status()["fr"] == "not loaded"
    audio(s, "Bonjour.", "fr", "jane")
    assert b.loaded == ["french", "french"]


def test_the_real_backend_loads_only_the_downloaded_files(tmp_path, monkeypatch):
    """_Pocket hands Pocket TTS the local config and local voice embeddings, never a name
    it would resolve on Hugging Face."""
    import sys
    import types

    from tokenvoice import synth as synth_mod

    calls = {}

    class TTSModel:
        @staticmethod
        def load_model(*a, **k):
            calls["load"] = (a, k)
            return "model"

    monkeypatch.setitem(sys.modules, "pocket_tts", types.SimpleNamespace(TTSModel=TTSModel))

    class Models:
        catalog = voices.MODELS

        def config(self, lang):
            return tmp_path / lang / "pocket.yaml"

        def embedding(self, lang, voice_id):
            return tmp_path / lang / f"{voice_id}.safetensors"

    p = synth_mod._Pocket(Models())
    assert p.load_model("german") == "model"
    assert calls["load"] == ((), {"config": str(tmp_path / "de" / "pocket.yaml")})
    assert p.voice_url("german", "anna") == str(tmp_path / "de" / "anna.safetensors")


# ---------- the real model ----------

def _weights_downloaded() -> bool:
    try:
        import pocket_tts  # noqa: F401

        from tokenvoice.client import data_dir
        from tokenvoice.models import Models

        return Models(data_dir() / "models").present("en")
    except Exception:
        return False


pocket = pytest.mark.skipif(not _weights_downloaded(), reason="the English model isn't downloaded (tokenvoice models)")


@pytest.fixture(scope="module")
def real():
    # Offline, so the load proves the model comes only from our verified local files.
    # huggingface_hub reads the variable at import, which collection may already have done.
    import huggingface_hub.constants as hf

    old_env, old_flag = os.environ.get("HF_HUB_OFFLINE"), hf.HF_HUB_OFFLINE
    os.environ["HF_HUB_OFFLINE"], hf.HF_HUB_OFFLINE = "1", True
    try:
        s = PocketSynth()
        s.warm("en")
        yield s
    finally:
        hf.HF_HUB_OFFLINE = old_flag
        if old_env is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = old_env


@pytest.mark.pocket
@pocket
def test_real_model_speaks_jane_at_24khz(real):
    a = audio(real, "The build finished.", "en", "jane")
    assert real.sample_rate == 24000
    assert a.dtype == np.float32 and a.ndim == 1
    assert 0.3 < a.size / real.sample_rate < 5 and np.abs(a).max() > 0.01


@pytest.mark.pocket
@pocket
def test_real_model_is_deterministic(real):
    a = audio(real, "All forty tests pass.", "en", "jane")
    b = audio(real, "All forty tests pass.", "en", "jane")
    assert a.size == b.size and np.allclose(a, b, atol=1e-6)


@pytest.mark.pocket
@pocket
def test_real_model_unknown_voice_falls_back_to_jane(real):
    a = audio(real, "Hello there.", "en", "cosette")
    b = audio(real, "Hello there.", "en", "jane")
    assert a.size == b.size and np.allclose(a, b, atol=1e-6)
