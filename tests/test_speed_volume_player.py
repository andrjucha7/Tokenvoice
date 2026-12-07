"""Player speed and volume (docs/scope.md, "Speed and volume").

Speed stretches time but keeps pitch. Position and seeks are in speech time, so at 2x a
second of listening covers two seconds of speech and back 5 s is always 5 s of speech.
Volume scales the samples. Both apply at once, even mid-reply.
"""

import time

import numpy as np
import pytest

from tokenvoice.player import ManualOut, Player

SR = 24000
HZ = 220.0


class SineSynth:
    """One second of a 220 Hz sine per character."""

    sample_rate = SR

    def status(self):
        return {"en": "ready", "de": "ready"}

    def stream(self, sentence, lang, voice_id):
        n = SR * len(sentence)
        t = np.arange(n) / SR
        yield (0.5 * np.sin(2 * np.pi * HZ * t)).astype(np.float32)


def ready(seconds=10):
    out = ManualOut()
    p = Player(SineSynth(), out)
    p.load("r", ["x" * seconds], "en", voice_id="jane")
    end = time.time() + 2
    while not p.snapshot().done:
        assert time.time() < end
        time.sleep(0.005)
    p.play()
    return p, out


def pitch(samples):
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    return np.argmax(spectrum) * SR / len(samples)


@pytest.mark.parametrize("speed", [0.75, 1.5, 2.0])
def test_a_second_of_listening_covers_speed_seconds_of_speech(speed):
    p, out = ready()
    p.speed = speed
    out.advance(2.0)
    assert p.position() == pytest.approx(2.0 * speed, abs=0.05)


@pytest.mark.parametrize("speed", [0.75, 1.5, 2.0])
def test_speed_keeps_the_pitch(speed):
    p, out = ready()
    p.speed = speed
    heard = out.advance(1.0)
    assert pitch(heard) == pytest.approx(HZ, abs=3)
    assert np.abs(heard).max() == pytest.approx(0.5, abs=0.06)  # no gaps, no clipping


def test_speed_change_mid_reply_keeps_the_place():
    p, out = ready()
    out.advance(1.0)
    p.speed = 2.0
    assert p.position() == pytest.approx(1.0, abs=0.05)
    out.advance(1.0)
    assert p.position() == pytest.approx(3.0, abs=0.05)


def test_seek_is_in_speech_time_at_any_speed():
    p, out = ready()
    p.speed = 2.0
    out.advance(3.0)  # 6 s of speech
    p.seek(-5)
    assert p.position() == pytest.approx(1.0, abs=0.05)


def test_fast_reply_still_finishes():
    p, out = ready(seconds=2)
    p.speed = 2.0
    out.advance(1.2)
    assert p.snapshot().finished


def test_volume_scales_the_samples():
    p, out = ready()
    loud = np.abs(out.advance(0.5)).max()
    p.volume = 0.3
    quiet = np.abs(out.advance(0.5)).max()
    assert quiet == pytest.approx(0.3 * loud, rel=0.02)
