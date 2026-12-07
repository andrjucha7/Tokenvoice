import time

import numpy as np
import pytest

from tokenvoice.player import SENTENCE_GAP_S, ManualOut, Player
from tokenvoice.synth import SynthUnavailable, ToneSynth

SR = 1000  # ToneSynth: 10 ms per char → "x" * 100 is 1.0 s of audio


def wait_done(player, timeout=2.0):
    end = time.time() + timeout
    while not player.snapshot().done:
        assert time.time() < end, "render did not finish"
        time.sleep(0.005)


@pytest.fixture
def setup():
    synth = ToneSynth(sample_rate=SR)
    out = ManualOut()
    return synth, out, Player(synth, out)


def test_loaded_reply_is_silent_until_play(setup):
    _, out, p = setup
    p.load("r1", ["x" * 100], "en", voice_id="jane")
    wait_done(p)
    assert not out.advance(0.5).any()
    p.play()
    assert out.advance(0.5).all()
    assert p.snapshot().position_s == 0.5


def test_pause_freezes_position(setup):
    _, out, p = setup
    p.load("r1", ["x" * 100], "en", voice_id="jane")
    wait_done(p)
    p.play()
    out.advance(0.3)
    p.pause()
    out.advance(0.5)
    assert p.position() == pytest.approx(0.3)


def test_seek_clamps_to_buffer(setup):
    _, out, p = setup
    p.load("r1", ["x" * 100], "en", voice_id="jane")
    wait_done(p)
    p.seek(-5)
    assert p.position() == 0
    p.seek(+5)
    assert p.position() == pytest.approx(1.0 + SENTENCE_GAP_S)


def test_back_and_forward_five_seconds(setup):
    _, out, p = setup
    p.load("r1", ["x" * 1000], "en", voice_id="jane")  # 10 s
    wait_done(p)
    p.play()
    out.advance(7)
    p.seek(-5)
    assert p.position() == pytest.approx(2)
    p.seek(+5)
    assert p.position() == pytest.approx(7)


def test_load_at_position(setup):
    _, out, p = setup
    p.load("r1", ["x" * 500], "en", voice_id="jane", at=3.0)
    assert p.position() == 3.0


def test_finishes_and_reports(setup):
    _, out, p = setup
    done = []
    p.on_finished = done.append
    p.load("r1", ["x" * 50], "en", voice_id="jane")
    wait_done(p)
    p.play()
    out.advance(2)
    s = p.snapshot()
    assert s.finished and not s.playing and done == ["r1"]
    p.play()  # play after the end starts over
    assert p.position() == 0 and p.snapshot().playing


def test_switching_back_reuses_render(setup):
    synth, out, p = setup
    p.load("a", ["aaa"], "en", voice_id="jane")
    wait_done(p)
    p.load("b", ["bbb"], "en", voice_id="jane")
    wait_done(p)
    p.load("a", ["aaa"], "en", voice_id="jane")
    assert p.snapshot().done
    assert [c[0] for c in synth.calls] == ["aaa", "bbb"]


def test_reply_reaches_the_synth_with_its_voice(setup):
    synth, out, p = setup
    p.load("r", ["hello"], "en", voice_id="anna")
    wait_done(p)
    assert synth.calls == [("hello", "en", "anna")]


def test_load_needs_a_voice(setup):
    """The conductor picks the voice (session, then config); the player never guesses one (S10)."""
    synth, out, p = setup
    with pytest.raises(TypeError):
        p.load("r", ["hallo"], "de")
    p.load("r", ["hallo"], "de", voice_id="michael")
    wait_done(p)
    assert synth.calls == [("hallo", "de", "michael")]


def test_render_cache_is_keyed_by_reply_and_voice(setup):
    synth, out, p = setup
    p.load("r", ["hi"], "en", voice_id="jane")
    wait_done(p)
    p.load("r", ["hi"], "en", voice_id="anna")
    wait_done(p)
    p.load("r", ["hi"], "en", voice_id="jane")
    assert p.snapshot().done and p.loaded() == "r"
    assert [c[2] for c in synth.calls] == ["jane", "anna"]


def test_same_reply_and_voice_in_another_language_is_a_new_render(setup):
    # The preview plays every language's test sentence as the reply "speak-test" (S9).
    synth, out, p = setup
    p.load("speak-test", ["Hi."], "en", voice_id="jane")
    wait_done(p)
    p.load("speak-test", ["Hallo."], "de", voice_id="jane")
    wait_done(p)
    assert synth.calls == [("Hi.", "en", "jane"), ("Hallo.", "de", "jane")]


def test_lru_evicts_old_renders(setup):
    synth, out, p = setup
    for i in range(6):
        p.load(f"r{i}", [f"s{i}"], "en", voice_id="jane")
        wait_done(p)
    p.load("r0", ["s0"], "en", voice_id="jane")
    wait_done(p)
    assert [c[0] for c in synth.calls].count("s0") == 2


def test_plays_while_still_rendering():
    synth = ToneSynth(sample_rate=SR, delay_s=0.02)
    out = ManualOut()
    p = Player(synth, out)
    p.load("r", ["x" * 100] * 5, "en", voice_id="jane")
    p.play()
    time.sleep(0.05)
    assert out.advance(0.05).any()
    assert not p.snapshot().done


def test_sentence_is_reported(setup):
    _, out, p = setup
    p.load("r", ["first one", "second"], "en", voice_id="jane")
    wait_done(p)
    p.play()
    out.advance(0.01)
    assert p.snapshot().sentence == "first one"
    out.advance(0.09 + SENTENCE_GAP_S + 0.01)
    assert p.snapshot().sentence == "second"


def test_bad_sentence_is_skipped():
    class Flaky(ToneSynth):
        def stream(self, sentence, lang, voice_id):
            if "bad" in sentence:
                raise ValueError("boom")
            yield from super().stream(sentence, lang, voice_id)

    p = Player(Flaky(sample_rate=SR), ManualOut())
    p.load("r", ["good", "bad", "fine"], "en", voice_id="jane")
    wait_done(p)
    assert p.snapshot().error is None and p.snapshot().buffered_s > 0


def test_unavailable_synth_sets_error():
    class Down(ToneSynth):
        def stream(self, sentence, lang, voice_id):
            raise SynthUnavailable("no model")
            yield np.zeros(1)

    p = Player(Down(sample_rate=SR), ManualOut())
    p.load("r", ["hi"], "en", voice_id="jane")
    wait_done(p)
    assert p.snapshot().error == "no model"


def test_stop_unloads(setup):
    _, out, p = setup
    p.load("r", ["x"], "en", voice_id="jane")
    p.stop()
    assert p.snapshot().reply_id is None and p.loaded() is None



class Gated(ToneSynth):
    """A sentence starting with a gated prefix waits for that gate before it yields audio."""

    def __init__(self, **kw):
        import threading

        super().__init__(**kw)
        self.gates = {"a00": threading.Event(), "b": threading.Event()}

    def stream(self, sentence, lang, voice_id):
        self.calls.append((sentence, lang, voice_id))
        for prefix, gate in self.gates.items():
            if sentence.startswith(prefix):
                gate.wait(5)
        yield np.full(10, 0.1, dtype=np.float32)


def wait_for(cond, timeout=5.0):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "timed out"
        time.sleep(0.002)


def test_a_background_render_waits_for_the_loaded_reply_between_sentences():
    synth = Gated(sample_rate=SR)
    p = Player(synth, ManualOut())
    p.load("old", [f"a{i:02d}" for i in range(20)], "en", voice_id="jane")
    wait_for(lambda: synth.calls)  # a00 is mid-sentence
    p.load("new", ["b0", "b1"], "en", voice_id="jane")  # the user switched session
    wait_for(lambda: len(synth.calls) == 2)  # b0 started
    synth.gates["a00"].set()  # the background sentence ends while b0 still renders
    time.sleep(0.1)
    assert [c[0] for c in synth.calls] == ["a00", "b0"]
    synth.gates["b"].set()
    wait_done(p)
    wait_for(lambda: len(synth.calls) == 22)  # then the old reply still finishes


def test_background_renders_run_when_nothing_is_loaded():
    synth = ToneSynth(sample_rate=SR)
    p = Player(synth, ManualOut())
    p.load("old", ["a" * 10] * 5, "en", voice_id="jane")
    p.stop()
    wait_for(lambda: len(synth.calls) == 5)


def _park_old_behind_new(synth, p):
    """`old` is parked between sentences, waiting for `new`, whose render is held at b0."""
    p.load("old", [f"a{i:02d}" for i in range(20)], "en", voice_id="jane")
    wait_for(lambda: synth.calls)
    p.load("new", ["b0", "b1"], "en", voice_id="jane")
    wait_for(lambda: len(synth.calls) == 2)
    synth.gates["a00"].set()
    time.sleep(0.05)
    assert [c[0] for c in synth.calls] == ["a00", "b0"]


def test_unloading_lets_a_waiting_background_render_go_on():
    synth = Gated(sample_rate=SR)
    p = Player(synth, ManualOut())
    _park_old_behind_new(synth, p)
    p.stop()  # nothing is loaded now, though b0 is still held
    wait_for(lambda: len(synth.calls) == 21)
    synth.gates["b"].set()


def test_close_ends_a_background_render_that_is_waiting():
    import threading

    synth = Gated(sample_rate=SR)
    p = Player(synth, ManualOut())
    _park_old_behind_new(synth, p)
    p.close()
    wait_for(lambda: not any(t.name == "synth-old" for t in threading.enumerate()))
    synth.gates["b"].set()
    assert len(synth.calls) == 2


# ---------- S8b: the Listen page's timeline ----------

def test_timeline_has_a_level_per_window_and_the_sentence_times(setup):
    _, _, p = setup
    p.load("r", ["x" * 20, "y" * 10], "en", voice_id="jane")  # 0.2 s, gap, 0.1 s, gap
    wait_done(p)
    t = p.timeline(step_s=0.04)
    gap = SENTENCE_GAP_S
    assert t["reply_id"] == "r" and t["done"] and t["step_s"] == 0.04
    assert t["length_s"] == pytest.approx(0.3 + 2 * gap, abs=0.01)
    assert len(t["levels"]) == int(t["length_s"] / 0.04)
    assert t["levels"][0] == 1.0 and t["levels"][int(0.25 / 0.04)] == 0.0  # speech loud, gap silent
    assert all(0.0 <= v <= 1.0 for v in t["levels"])
    s1, s2 = t["sentences"]
    assert s1 == {"text": "x" * 20, "start_s": 0.0, "end_s": pytest.approx(0.2, abs=0.01)}
    assert s2["text"] == "y" * 10
    assert s2["start_s"] == pytest.approx(0.2 + gap, abs=0.01)
    assert s2["end_s"] == pytest.approx(0.3 + gap, abs=0.01)


def test_timeline_while_rendering_covers_what_is_there_so_far():
    # The Listen page polls before the sentence is fully rendered: the sentence still
    # rendering ends where the audio ends, and `done` says more is coming.
    synth = Gated(sample_rate=SR)
    p = Player(synth, ManualOut())
    p.load("r", ["x0", "b1"], "en", voice_id="jane")
    wait_for(lambda: len(synth.calls) == 2)
    t = p.timeline(step_s=0.001)
    assert not t["done"]
    s1, s2 = t["sentences"]
    assert s1["start_s"] == 0.0 and s1["end_s"] == pytest.approx(10 / SR, abs=0.001)
    assert s2["text"] == "b1" and s2["start_s"] == s2["end_s"] == t["length_s"]
    synth.gates["b"].set()
    p.close()


def test_timeline_is_none_when_nothing_is_loaded(setup):
    assert setup[2].timeline() is None
